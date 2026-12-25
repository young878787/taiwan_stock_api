"""Fugle 15 分K 回補：解析、核對、優先序、續傳、鎖與失敗處理。

回應依官方文件的格式組成（沒有金鑰，無法錄製真實回應）。
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta

import httpx
import polars as pl
import pytest

from conftest import ensure_user, make_daily_bars

from kstock import backfill_intraday as backfill
from kstock.adapters.intraday.fugle import FugleClient, InvalidKey, parse
from kstock.ingest.lock import collector_lock
from kstock.obs import NetworkError, RateLimited, UpstreamSchemaChanged
from kstock.serving.layout import dumps, symbols_path, write_atomic
from kstock.userstate import UserStates

DAY = date(2026, 4, 23)
KEY = "fugle-secret-key-1"
TARGETS = [("2330", "TSE")]
OFFICIAL = (100.0, 107.0, 98.0, 105.0)


def _bar(moment: datetime, o: float, h: float, lo: float, c: float, volume: int) -> dict:
    return {"date": f"{moment.isoformat()}.000+08:00", "open": o, "high": h, "low": lo, "close": c, "volume": volume}


def _day(day: date = DAY) -> list[dict]:
    """開 100、高 107、低 98、收 105；18 根加上 13:30 收盤撮合。"""
    opened = datetime(day.year, day.month, day.day, 9)
    bars = [_bar(opened + timedelta(minutes=15 * i), 100, 107 if i == 3 else 103, 98 if i == 5 else 99, 102, 10) for i in range(18)]
    return [*bars, _bar(opened + timedelta(minutes=270), 105, 105, 105, 105, 500)]


def _payload(data: list[dict], symbol: str = "2330") -> dict:
    return {"symbol": symbol, "exchange": "TWSE", "timeframe": "15", "data": data, "sort": "asc"}


@pytest.fixture
def settings(test_settings):
    return dataclasses.replace(test_settings, fugle_api_key=KEY)


def _client(settings, handler) -> tuple[FugleClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return FugleClient(settings, httpx.Client(transport=httpx.MockTransport(record), timeout=5)), seen


def _ok(request: httpx.Request) -> httpx.Response:
    symbol = request.url.path.rsplit("/", 1)[1]
    return httpx.Response(200, json=_payload(_day(), symbol))


def _official(store, prices=OFFICIAL, day: date = DAY, symbol: str = "2330") -> None:
    columns = [pl.lit(v).alias(k) for k, v in zip(("open", "high", "low", "close"), prices, strict=True)]
    store.write_normalized("daily", make_daily_bars(symbol, [day.isoformat()], [1.0]).with_columns(columns))


def _run(settings, client, targets=TARGETS, start=DAY, end=DAY, **kwargs):
    return backfill.run(settings, client, targets, start, end, sleep=kwargs.pop("sleep", lambda _: None), say=lambda _: None)


# ── 解析 ──


def test_closing_auction_joins_the_last_bar_and_lots_become_shares():
    bars = parse(_payload(_day()), "2330", "TSE")
    assert bars.height == 18 and bars["date"][-1] == datetime(2026, 4, 23, 13, 15)
    last = bars.row(-1, named=True)
    assert (last["open"], last["high"], last["close"], last["volume_shares"]) == (100.0, 105.0, 105.0, 510_000)
    assert bars["volume_shares"][0] == 10_000 and bars["complete"].all() and set(bars["source"]) == {"fugle"}


def test_closing_auction_alone_still_becomes_the_last_bar():
    bars = parse(_payload(_day()[-1:]), "2330", "TSE")
    assert bars["date"].to_list() == [datetime(2026, 4, 23, 13, 15)]


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"message": "x"},
        _payload(_day(), "2317"),
        {**_payload(_day()), "timeframe": "5"},
        _payload([{"date": "2026-04-23T09:00:00.000+08:00", "open": 1}]),
        _payload([_bar(datetime(2026, 4, 23, 9, 7), 1, 1, 1, 1, 1)]),
        _payload([_bar(datetime(2026, 4, 23, 14, 0), 1, 1, 1, 1, 1)]),
    ],
)
def test_unexpected_payload_is_rejected(payload):
    with pytest.raises(UpstreamSchemaChanged):
        parse(payload, "2330", "TSE")


def test_request_asks_for_fifteen_minutes_and_keeps_the_key_in_the_header(settings):
    client, seen = _client(settings, _ok)
    client.candles("2330", "TSE", date(2026, 1, 1), DAY)
    assert dict(seen[0].url.params) == {
        "from": "2026-01-01", "to": "2026-04-23", "timeframe": "15", "sort": "asc", "fields": "open,high,low,close,volume",
    }
    assert seen[0].headers["X-API-KEY"] == KEY and KEY not in str(seen[0].url)


@pytest.mark.parametrize(
    ("status", "error"),
    [(401, InvalidKey), (403, InvalidKey), (429, RateLimited), (500, NetworkError), (400, UpstreamSchemaChanged)],
)
def test_http_errors_are_classified_without_leaking_the_key(settings, status, error):
    client, _ = _client(settings, lambda _: httpx.Response(status, json={"message": KEY}))
    with pytest.raises(error) as caught:
        client.candles("2330", "TSE", DAY, DAY)
    assert KEY not in str(caught.value)


def test_no_data_is_an_empty_table(settings):
    client, _ = _client(settings, lambda _: httpx.Response(404, json={}))
    assert client.candles("2330", "TSE", DAY, DAY).is_empty()


# ── 回補 ──


def test_windows_stay_under_one_year():
    assert backfill.windows(date(2023, 5, 23), date(2025, 2, 1)) == [
        (date(2023, 5, 23), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 12, 31)), (date(2025, 1, 1), date(2025, 2, 1)),
    ]
    assert backfill.windows(date(2025, 2, 1), date(2025, 1, 1)) == []


def test_matching_day_is_written_once_and_replaces_live_bars(settings, store):
    _official(store)
    own = parse(_payload(_day()), "2330", "TSE").with_columns(pl.lit("mis").alias("source"), pl.lit(1.0).alias("low"))
    store.write_normalized("bars_15m", own)
    client, seen = _client(settings, _ok)
    summary = _run(settings, client)
    bars = store.read_normalized("bars_15m")
    assert (summary.days, summary.rows, bars.height) == (1, 18, 18)
    assert set(bars["source"]) == {"fugle"} and bars["low"].min() == 98.0

    assert _run(settings, client).rows == 0 and len(seen) == 1  # 做過的不再請求
    store.write_normalized("bars_15m", own)
    assert set(store.read_normalized("bars_15m")["source"]) == {"fugle"}  # 自行收錄的蓋不回來


def test_day_that_differs_from_the_official_bar_is_not_written(settings, store):
    _official(store, (100.0, 108.0, 98.0, 105.0))
    client, _ = _client(settings, _ok)
    summary = _run(settings, client)
    assert summary.mismatched == ["2330 2026-04-23"] and summary.rows == 0
    assert store.read_normalized("bars_15m").is_empty()


def test_day_without_an_official_bar_waits_and_is_retried(settings, store):
    client, seen = _client(settings, _ok)
    assert _run(settings, client).waiting == 1 and store.read_normalized("bars_15m").is_empty()
    _official(store)
    assert _run(settings, client).rows == 18 and len(seen) == 2


def test_rate_limit_waits_then_continues(settings, store):
    _official(store)
    replies = iter([httpx.Response(429), httpx.Response(429)])
    client, seen = _client(settings, lambda r: next(replies, None) or _ok(r))
    waits: list[float] = []
    assert _run(settings, client, sleep=waits.append).rows == 18
    assert len(seen) == 3 and waits.count(60.0) == 2


def test_one_unreachable_symbol_does_not_stop_the_rest(settings, store):
    _official(store, symbol="2317")
    client, _ = _client(settings, lambda r: httpx.Response(502) if r.url.path.endswith("2330") else _ok(r))
    summary = _run(settings, client, [*TARGETS, ("2317", "TSE")])
    assert summary.rows == 18 and len(summary.failed) == 1


def test_repeated_connection_failures_abort(settings):
    client, seen = _client(settings, lambda _: httpx.Response(502))
    with pytest.raises(NetworkError):
        _run(settings, client, [(str(code), "TSE") for code in range(1101, 1111)])
    assert len(seen) == backfill.MAX_FAILURES * 4


# ── 指令 ──


@pytest.fixture
def listed(settings):
    rows = [{"symbol": "2330", "market": "TSE", "status": "active"}, {"symbol": "2317", "market": "TSE", "status": "active"}]
    write_atomic(symbols_path(settings.serve_dir), dumps({"symbols": rows}))


ARGS = ["--symbols", "2330", "--start", DAY.isoformat(), "--end", DAY.isoformat()]


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(backfill, "now_taipei", lambda: datetime(2026, 4, 24, 20, 0))
    monkeypatch.setattr(backfill, "INTERVAL_S", 0.0)


@pytest.mark.usefixtures("listed", "quick")
def test_command_writes_under_the_lock_and_never_prints_the_key(settings, store, capsys):
    _official(store)
    client, _ = _client(settings, _ok)
    assert backfill.main(ARGS, settings=settings, client=client) == 0
    out = capsys.readouterr()
    assert "18 根" in out.out and KEY not in out.out + out.err
    logs = "".join(p.read_text(encoding="utf-8") for p in settings.log_dir.rglob("*.jsonl"))
    assert "normalized_written" in logs and KEY not in logs


@pytest.mark.usefixtures("listed", "quick")
def test_command_refuses_while_the_daemon_holds_the_lock(settings, capsys):
    client, seen = _client(settings, _ok)
    with collector_lock(settings, wait=False):
        assert backfill.main(ARGS, settings=settings, client=client) == 2
    assert not seen and "daemon" in capsys.readouterr().err


@pytest.mark.usefixtures("listed", "quick")
def test_missing_key_unknown_symbol_and_dry_run_never_connect(settings, test_settings, capsys):
    client, seen = _client(settings, _ok)
    assert backfill.main(ARGS, settings=test_settings, client=client) == 1
    assert "FUGLE_API_KEY" in capsys.readouterr().err
    assert backfill.main(["--symbols", "9999"], settings=settings, client=client) == 1
    assert backfill.main([*ARGS, "--dry-run"], settings=test_settings, client=client) == 0
    assert "還要 1 次請求" in capsys.readouterr().out and not seen


@pytest.mark.usefixtures("listed", "quick")
def test_rejected_key_aborts_at_once(settings, capsys):
    client, seen = _client(settings, lambda _: httpx.Response(401))
    assert backfill.main(ARGS, settings=settings, client=client) == 1
    assert len(seen) == 1 and "金鑰" in capsys.readouterr().err


@pytest.mark.usefixtures("listed", "quick")
def test_default_targets_put_the_watchlist_first(settings, store):
    for symbol in ("2330", "2317"):
        _official(store, symbol=symbol)
    assert {s for s, _ in backfill.default_targets(settings, date(2026, 4, 24))} == {"2330", "2317"}
    for username, symbols in (("owner", ["9999"]), ("family", ["2317", "9999"])):  # 兩個人的清單 id 可以相同
        UserStates(settings).of(ensure_user(settings, username).id).put_watchlist({
            "id": "0b9c1a52-6f0e-4b52-9a55-0d3c5f1b2a77", "name": "自選", "symbols": symbols,
            "updated_at": "2026-04-24T08:00:00+08:00",
        })
    assert backfill.default_targets(settings, date(2026, 4, 24)) == [("2317", "TSE"), ("2330", "TSE")]
