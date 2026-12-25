"""`weekly_refresh` 工作：instrument、下市清單、兩年日曆、覆蓋率摘要、年底成本表提醒。"""

from __future__ import annotations

import io
import json
from datetime import date, datetime
from pathlib import Path

import httpx
import polars as pl
import pytest

from kstock.adapters.official import OfficialClient
from kstock.config.settings import Settings
from kstock.ingest.job import JobContext
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import TAIPEI, NetworkError, UpstreamSchemaChanged, setup_logging, shutdown_logging
from kstock.obs.alerts import AlertStore
from kstock.storage.market import MarketStore
from kstock.universe import weekly_refresh as module

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http"
BLOCKED = (FIXTURES / "twse/blocked/security_page_synthetic.html").read_bytes()
SUNDAY = datetime(2026, 12, 20, 10, 0, tzinfo=TAIPEI)
_COSTS = [
    {"category": "stock", "effective_from": "2008-01-01", "effective_to": None, "status": "enacted"},
    {"category": "bond_etf", "effective_from": "2017-01-01", "effective_to": "2031-06-30", "status": "enacted"},
    {"category": "bond_etf", "effective_from": "2031-07-01", "effective_to": None, "status": "pending_legislation"},
    {"category": "day_trade_stock", "effective_from": "2017-04-28", "effective_to": "2027-05-05", "status": "enacted"},
    {"category": "old", "effective_from": "2008-01-01", "effective_to": "2009-12-31", "status": "enacted"},
]


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class Official:
    """`override[端點]` 可換掉某個端點的回應。"""

    def __init__(self) -> None:
        self.override: dict[str, bytes] = {}
        self.isin: dict[str, bytes] = {}  # strMode → 換掉的頁面
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path.rsplit("/", 1)[1]
        self.calls.append(endpoint)
        if endpoint == "C_public.jsp":
            mode = request.url.params["strMode"]
            return httpx.Response(200, content=self.isin.get(mode) or _fixture(f"twse/isin/{mode}.html"))
        if endpoint in self.override:
            return httpx.Response(200, content=self.override[endpoint])
        if endpoint == "suspendListingCsvAndHtml":
            return httpx.Response(200, content=_fixture("twse/suspend_listing/all.csv"))
        year = request.url.params["date"][:4]
        if endpoint == "holidaySchedule":
            name = "rwd_2026" if year == "2026" else "rwd_default_returns_2027"
            return httpx.Response(200, content=_fixture(f"twse/holiday_schedule/{name}.json"))
        if year in ("2008", "2025"):  # 2008.json 是沒帶分頁參數的 10 筆反例，完整版是 _size100
            name = "2008_size100" if year == "2008" else "2025"
            return httpx.Response(200, content=_fixture(f"tpex/delisted/{name}.json"))
        empty = {"stat": "ok", "tables": [{"fields": ["股票代號", "公司名稱", "終止上櫃日期"], "data": []}]}
        return httpx.Response(200, content=json.dumps(empty).encode())


def _instrument(symbol: str) -> pl.DataFrame:
    row = {
        "symbol": symbol, "name": "n", "market": "TSE", "industry": "半導體業", "list_date": None,
        "delist_date": None, "status": "active", "snapshot_date": date(2026, 12, 20),
    }
    return pl.DataFrame([row], schema=TABLE_DTYPES["instrument"])


@pytest.fixture
def official() -> Official:
    return Official()


@pytest.fixture
def settings(test_settings) -> Settings:
    contracts = test_settings.project_root / "contracts"
    contracts.mkdir(parents=True, exist_ok=True)
    (contracts / "cost_schedule.json").write_text(json.dumps({"entries": _COSTS}), encoding="utf-8")
    return test_settings


def _run(settings, official: Official, now: datetime = SUNDAY):
    client = httpx.Client(transport=httpx.MockTransport(official.handler), timeout=5)
    ctx = JobContext(
        trade_date=now.date(), run_id="r-weekly-1", settings=settings, store=MarketStore(settings_=settings),
        official=OfficialClient(client, min_interval_s=0), clock=lambda: now,
    )
    return module.weekly_refresh(ctx)


def _alerts(settings) -> list[dict]:
    return AlertStore(settings).list(open_only=True)


def _manifest(settings) -> pl.DataFrame:
    [path] = (settings.data_dir / "universe" / "manifests").glob("delisted_official_*.csv")
    assert path.name == "delisted_official_20261220.csv"
    return pl.read_csv(path, infer_schema_length=0)


def test_refreshes_every_reference(settings, official):
    result = _run(settings, official)
    store = MarketStore(settings_=settings)
    instruments = store.read_normalized("instrument")
    assert dict(instruments.group_by("market").len().iter_rows()) == {"TSE": 16, "OTC": 10, "EMG": 3}
    assert set(instruments["snapshot_date"]) == {date(2026, 12, 20)}
    manifest = _manifest(settings)
    assert manifest.columns == ["symbol", "name", "delist_date", "source"]
    assert set(manifest["source"]) == {"twse_terminated", "tpex_delisted"}
    assert manifest.filter(pl.col("symbol") == "2314")["delist_date"].to_list() == ["2026-12-21"]
    assert manifest.filter(pl.col("symbol") == "6747")["delist_date"].to_list() == ["2025-12-04"]
    assert official.calls.count("deListed") == 2026 - 2007 + 1
    calendar = store.read_normalized("calendar")
    assert set(calendar["date"].dt.year()) == {2026, 2027}
    summary = json.loads((settings.data_dir / "quality" / "coverage.json").read_text(encoding="utf-8"))
    assert summary["end"] == "2026-12-19" and "totals" in summary
    assert result.detail["calendar_years"] == [2026, 2027] and result.detail["delisted"] == manifest.height
    assert result.detail["instrument"] == 29 and result.rows == 29 + manifest.height


def test_cache_that_differs_from_the_database_raises_an_alert(settings, official):
    november = SUNDAY.replace(month=11, day=22)  # 避開 12 月的成本表提醒
    assert _run(settings, official, november).detail["cache_mismatch"] == 0 and not _alerts(settings)
    store = MarketStore(settings_=settings)
    with store.database.connection() as conn:
        conn.execute("UPDATE market.instrument SET name = '被改過' WHERE symbol = '2330'")
    official.isin["2"] = BLOCKED  # 這一輪不改寫 instrument
    assert _run(settings, official, november).detail["cache_mismatch"] == 1
    [alert] = _alerts(settings)
    assert (alert["rule"], alert["light"]) == ("market_cache_mismatch", "red") and "instrument" in alert["message"]
    store.rebuild("instrument")
    _run(settings, official, november)
    assert not _alerts(settings)


def test_cost_schedule_reminder_only_in_december(settings, official):
    _run(settings, official, SUNDAY.replace(month=11, day=22))
    assert not _alerts(settings)


def test_december_reminder_reads_deadlines_from_the_contract(settings, official):
    _run(settings, official)
    _run(settings, official, SUNDAY.replace(day=27))
    [alert] = _alerts(settings)
    assert (alert["rule"], alert["key"], alert["light"]) == ("cost_schedule_review", "2026", "yellow")
    message = alert["message"]
    assert "day_trade_stock 至 2027-05-05" in message and "bond_etf 至 2031-06-30" in message
    assert "2031-07-01" in message and "2009-12-31" not in message
    assert message.index("2027-05-05") < message.index("2031-06-30")  # 近的排前面


def _logged(settings) -> str:
    return "".join(f.read_text(encoding="utf-8") for f in settings.log_dir.rglob("*.jsonl"))


@pytest.mark.parametrize("mode", ["2", "4", "5"])
def test_any_broken_market_keeps_the_old_instrument_table(settings, official, mode):
    """第三頁才壞也一樣：前兩頁不得先寫進去。"""
    store = MarketStore(settings_=settings)
    store.write_reference_table("instrument", _instrument("1101"), ["symbol"])
    before = store.states()
    official.isin[mode] = BLOCKED
    setup_logging(settings, stream=io.StringIO())
    try:
        result = _run(settings, official)
    finally:
        shutdown_logging()
    assert result.detail["instrument"] == "kept_old"
    after = MarketStore(settings_=settings)
    assert {k: v for k, v in after.states().items() if k in before} == before
    assert after.read_normalized("instrument")["symbol"].to_list() == ["1101"]
    assert "instrument_refresh_failed" in _logged(settings)


@pytest.mark.parametrize(("rows", "outcome"), [(17, "kept_old"), (16, 29)])  # 樣本上市 16 檔：16/17 < 0.95
def test_too_few_rows_keep_the_old_instrument_table(settings, official, rows, outcome):
    """基準只算近期快照：很久以前就消失的代碼不能讓正常的清單被拒收。"""
    recent = [_instrument(f"7{n:03}") for n in range(rows)]
    stale = [_instrument(f"8{n:03}").with_columns(snapshot_date=pl.lit(date(2020, 1, 1))) for n in range(50)]
    store = MarketStore(settings_=settings)
    store.write_reference_table("instrument", pl.concat(recent + stale), ["symbol"])
    assert _run(settings, official).detail["instrument"] == outcome
    kept = MarketStore(settings_=settings).read_normalized("instrument")
    assert kept.height == rows + 50 + (0 if outcome == "kept_old" else 29)  # 合併寫入，舊代碼保留


def test_fails_when_there_is_no_instrument_table_at_all(settings, official):
    official.isin["4"] = BLOCKED
    with pytest.raises(NetworkError, match="instrument"):
        _run(settings, official)
    assert not MarketStore(settings_=settings).normalized_files("instrument")
    assert _manifest(settings).height and (settings.data_dir / "quality" / "coverage.json").exists()


def test_unpublished_next_year_is_skipped(settings, official):
    official.override["holidaySchedule"] = _fixture("twse/holiday_schedule/rwd_2026.json")
    result = _run(settings, official)
    assert result.detail["calendar_years"] == [2026]


def test_broken_delisted_list_fails_after_other_steps_ran(settings, official):
    official.override["suspendListingCsvAndHtml"] = b"unexpected"
    with pytest.raises(UpstreamSchemaChanged):
        _run(settings, official)
    assert not (settings.data_dir / "universe" / "manifests").exists()  # 不寫半套清單
    assert MarketStore(settings_=settings).read_normalized("calendar").height > 0
    assert (settings.data_dir / "quality" / "coverage.json").exists()


def test_registry_runs_weekly_refresh(settings):
    from kstock.daemon.registry import default_registry

    assert default_registry(settings)["weekly_refresh"] is module.weekly_refresh
