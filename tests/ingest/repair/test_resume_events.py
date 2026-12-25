"""補回減資表起點以前的停牌期間價格調整：候選判定、基準價換算、冪等與中途失敗。"""

from __future__ import annotations

from datetime import date, timedelta

import httpx
import polars as pl
import pytest

from kstock.adapters.official import OfficialClient
from kstock.config.settings import settings
from kstock.ingest.repair import resume_events
from kstock.models.schema import TABLE_DTYPES
from kstock.quality.price_jumps import load_price_limits
from kstock.storage.market import MarketStore

SESSIONS = [day for i in range(60) if (day := date(2010, 5, 3) + timedelta(days=i)).weekday() < 5]
RESUME = SESSIONS[30]


def seed(store: MarketStore, symbol: str, market: str, prices: dict[date, float | None]) -> None:
    rows = [
        {
            "symbol": symbol, "market": market, "date": day, "open": price, "high": price, "low": price, "close": price,
            "volume_shares": 1000 if price else 0, "turnover_twd": 1.0, "trade_count": 1,
            "source": "twse" if market == "TSE" else "tpex",
        }
        for day, price in prices.items()
    ]
    store.write_normalized("daily", pl.DataFrame(rows, schema=TABLE_DTYPES["daily"]))


def halted(before: float, after: float, *, placeholder: bool = False) -> dict[date, float | None]:
    """第 20～29 個交易日停牌，第 30 個恢復；`placeholder` 時恢復前一天先有一列無成交。"""
    prices: dict[date, float | None] = {day: before for day in SESSIONS[:20]}
    if placeholder:
        prices[SESSIONS[29]] = None
    return prices | {day: after for day in SESSIONS[30:]}


@pytest.fixture
def market(test_settings):
    store = MarketStore(settings_=test_settings)
    seed(store, "1101", "TSE", {day: 30.0 for day in SESSIONS})  # 交易日軸
    seed(store, "2357", "TSE", halted(50.4, 240.5, placeholder=True))
    seed(store, "4506", "OTC", halted(13.55, 15.95))
    seed(store, "2002", "TSE", halted(20.0, 20.5))  # 只是停牌，價格沒有調整
    seed(store, "0050", "TSE", halted(50.0, 200.0))  # 不是普通股
    shares = [("2357", SESSIONS[0], 4_246_778_000), ("2357", SESSIONS[-1], 637_016_700)]
    frame = pl.DataFrame(
        [{"symbol": s, "market": "TSE", "date": d, "shares_issued": n, "source": "twse"} for s, d, n in shares],
        schema=TABLE_DTYPES["issued_shares"],
    )
    store.write_normalized("issued_shares", frame)
    return store


def official(fail: str | None = None):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if fail and fail in request.url.host:
            return httpx.Response(428)
        if "twse" in request.url.host:
            fields = ["證券代號", "證券名稱", "本日漲停價", "前日收盤價", "本日跌停價", "最近成交日", "可否零股交易"]
            rows = [["2357", "華碩", "240.50", "225.00", "209.50", "x", "可"], ["2002", "中鋼", "21.40", "20.00", "18.60", "x", "可"]]
            return httpx.Response(200, json={"stat": "OK", "date": f"{RESUME:%Y%m%d}", "fields": fields, "data": rows})
        table = {"fields": ["代號", "名稱", "收盤", "漲跌"], "data": [["4506", "崇友", "15.95", "+0.90"]]}
        return httpx.Response(200, json={"stat": "ok", "date": f"{RESUME:%Y%m%d}", "tables": [table]})

    client = httpx.Client(transport=httpx.MockTransport(handler), timeout=5)
    return OfficialClient(client, sleep=lambda seconds: None), calls


def run(store: MarketStore, client: OfficialClient, **options):
    return resume_events.run(store, client, load_price_limits(settings.contracts_dir), **options)


def test_events_come_from_the_official_reference_price(market):
    client, calls = official()
    report = run(market, client)
    assert (report.candidates, report.requests, report.unchanged, report.missing) == (3, 2, 1, [])
    events = market.read_normalized("adj_event").sort("symbol")
    assert events.select("symbol", "ex_date", "prev_close", "ref_price", "kind", "source").rows() == [
        ("2357", RESUME, 50.4, 225.0, "capital_reduction", "twse"),
        ("4506", RESUME, 13.55, 15.05, "other", "tpex"),
    ]
    # 重跑只剩沒有事件的那一筆，不會重複寫
    again = run(market, official()[0])
    assert (again.candidates, len(again.events)) == (1, 0)


def test_dry_run_sends_nothing_and_writes_nothing(market):
    client, calls = official()
    report = run(market, client, dry_run=True)
    assert (report.candidates, report.requests, calls) == (3, 2, [])
    assert market.read_normalized("adj_event").height == 0


def test_a_blocked_source_keeps_what_was_already_fetched(market):
    report = run(market, official(fail="tpex")[0])
    assert "OTC" in report.stopped
    assert market.read_normalized("adj_event")["symbol"].to_list() == ["2357"]


def test_missing_from_the_official_table_is_reported(market):
    seed(market, "3018", "TSE", halted(10.0, 30.0))
    assert run(market, official()[0]).missing == [f"3018 {RESUME.isoformat()}"]
