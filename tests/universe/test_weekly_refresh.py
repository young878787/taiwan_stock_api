"""`weekly_refresh` 工作：instrument、下市清單、兩年日曆、覆蓋率摘要、年底成本表提醒。"""

from __future__ import annotations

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
from kstock.obs import TAIPEI, UpstreamSchemaChanged
from kstock.obs.alerts import AlertStore
from kstock.storage.market import MarketStore
from kstock.universe import weekly_refresh as module

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "http"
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
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path.rsplit("/", 1)[1]
        self.calls.append(endpoint)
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


class FinMind:
    frame: pl.DataFrame | Exception

    def __init__(self, **kwargs) -> None:
        pass

    def get_instruments(self) -> pl.DataFrame:
        if isinstance(FinMind.frame, Exception):
            raise FinMind.frame
        return FinMind.frame


def _instrument(symbol: str) -> pl.DataFrame:
    row = {
        "symbol": symbol, "name": "n", "market": "TSE", "industry": "半導體業", "list_date": None,
        "delist_date": None, "status": "active", "snapshot_date": date(2026, 12, 20),
    }
    return pl.DataFrame([row], schema=TABLE_DTYPES["instrument"])


@pytest.fixture
def official() -> Official:
    return Official()


@pytest.fixture(autouse=True)
def fake_finmind(monkeypatch):
    FinMind.frame = _instrument("2330")
    monkeypatch.setattr(module, "FinMindAdapter", FinMind)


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
    return AlertStore.from_settings(settings).list(open_only=True)


def _manifest(settings) -> pl.DataFrame:
    [path] = (settings.data_dir / "universe" / "manifests").glob("delisted_official_*.csv")
    assert path.name == "delisted_official_20261220.csv"
    return pl.read_csv(path, infer_schema_length=0)


def test_refreshes_every_reference(settings, official):
    result = _run(settings, official)
    store = MarketStore(settings_=settings)
    assert store.read_normalized("instrument")["symbol"].to_list() == ["2330"]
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
    assert result.rows == 1 + manifest.height


def test_cache_that_differs_from_the_database_raises_an_alert(settings, official):
    november = SUNDAY.replace(month=11, day=22)  # 避開 12 月的成本表提醒
    assert _run(settings, official, november).detail["cache_mismatch"] == 0 and not _alerts(settings)
    store = MarketStore(settings_=settings)
    with store.database.connection() as conn:
        conn.execute("UPDATE market.instrument SET name = '被改過' WHERE symbol = '2330'")
    FinMind.frame = httpx.ConnectError("boom")  # 這一輪不改寫 instrument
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


def test_finmind_failure_keeps_old_instrument_file(settings, official):
    MarketStore(settings_=settings).write_reference_table("instrument", _instrument("1101"), ["symbol"])
    FinMind.frame = httpx.ConnectError("boom")
    result = _run(settings, official)
    assert result.detail["instrument"] == "kept_old"
    assert MarketStore(settings_=settings).read_normalized("instrument")["symbol"].to_list() == ["1101"]


@pytest.mark.parametrize("failure", [httpx.ConnectError("boom"), pl.DataFrame(schema=TABLE_DTYPES["instrument"])])
def test_fails_when_there_is_no_instrument_table_at_all(settings, official, failure):
    FinMind.frame = failure
    with pytest.raises(Exception, match="instrument"):
        _run(settings, official)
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
