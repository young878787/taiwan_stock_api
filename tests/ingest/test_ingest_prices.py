"""`prices`：一日上市櫃價量＋指數入庫、冪等、暫值／最終值、錯誤分類、現場回應。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import httpx
import polars as pl
import pytest
from conftest import make_daily_bars
from ingest_support import DAY, LOW_FLOORS, PREV_DAY, Env, at, load, no_data_payload

from kstock.ingest.daily_prices import prices
from kstock.ingest.job import IngestState
from kstock.obs import HolidayError, RateLimited, UpstreamNotReady, UpstreamSchemaChanged


@pytest.fixture
def env(test_settings) -> Env:
    return Env(test_settings)


def _run(env: Env, day: date = DAY):
    return prices(env.ctx(day), floors=LOW_FLOORS)


def _empty_tables(payload, _):
    for table in payload["tables"]:
        table["data"] = []
    return payload


def _set_calendar(env: Env, day: date, trading: bool) -> None:
    env.store.write_normalized("calendar", pl.DataFrame({
        "date": [day], "is_trading_day": [trading], "market": ["TSE"], "note": [""], "source": ["twse"]}))


def test_one_day_whole_market(env):
    result = _run(env)

    tse, otc = env.row("daily", "2330"), env.row("daily", "6488")
    assert (tse["market"], tse["source"], tse["close"], tse["volume_shares"]) == ("TSE", "twse", 2195.0, 28_841_692)
    assert (otc["market"], otc["source"], otc["close"]) == ("OTC", "tpex", 569.0)
    daily = env.rows("daily")
    assert {"00878", "00679B"} <= set(daily["symbol"])  # ETF 有入庫
    assert not {"700019", "72572U"} & set(daily["symbol"])  # 權證排除
    assert env.row("daily", "1312A")["close"] is None  # 有量無價
    index = {r["index_id"]: r for r in env.rows("index_daily").to_dicts()}
    assert set(index) == {"TAIEX", "TAIEX_TRI", "TPEX"}
    assert (index["TAIEX"]["open"], index["TAIEX"]["close"]) == (38879.71, 39520.69)
    assert (index["TAIEX_TRI"]["open"], index["TAIEX_TRI"]["close"]) == (None, 91527.63)
    assert index["TPEX"]["close"] == 304.8
    assert result.rows == daily.height + 3
    assert {"2330", "6488"} <= result.changed_symbols and "TAIEX" not in result.changed_symbols
    assert IngestState.load(env.settings) == IngestState(provisional_volume_date=DAY, final_through=None)


def test_rerun_is_idempotent(env):
    _run(env)
    before = env.hashes()
    again = _run(env)
    assert env.hashes() == before
    assert again.changed_symbols == frozenset()


def test_past_day_is_final(env):
    env.now = at(date(2026, 12, 22), "09:00")
    _run(env)
    assert IngestState.load(env.settings) == IngestState(provisional_volume_date=None, final_through=DAY)


def test_catch_up_of_previous_day_keeps_todays_provisional_mark(env):
    _run(env)
    env.replay.overrides["twse/mi_5mins_hist"] = lambda payload, _: payload
    _run(env, PREV_DAY)
    assert IngestState.load(env.settings) == IngestState(provisional_volume_date=DAY, final_through=PREV_DAY)


def test_final_day_is_never_overwritten_with_provisional(env):
    IngestState(final_through=DAY).save(env.settings)
    env.now = at(DAY, "14:30")
    with pytest.raises(UpstreamNotReady):
        _run(env)  # 改走最終值流程：17:46 前不得採用
    assert env.replay.calls == [] and env.hashes() == {}

    env.now = at(DAY, "18:30")
    _run(env)
    assert env.replay.count("twse/mi_index") == 2 and 60 in env.slept  # 最終值流程抓兩次
    assert IngestState.load(env.settings) == IngestState(final_through=DAY)


def test_official_table_decides_market(env):
    env.store.write_normalized("daily", make_daily_bars("6488", ["2026-12-21"], [1.0], market="TSE")
                               .with_columns(pl.lit("finmind").alias("source")))
    _run(env)
    row = env.row("daily", "6488")
    assert (row["market"], row["source"], row["close"]) == ("OTC", "tpex", 569.0)


def test_otc_not_ready_keeps_listed_data_and_points_at_failing_endpoint(env):
    env.replay.overrides["tpex/daily_quotes"] = _empty_tables
    ctx = env.ctx()
    with pytest.raises(UpstreamNotReady):
        prices(ctx, floors=LOW_FLOORS)
    assert (ctx.official.last.source, ctx.official.last.endpoint) == ("tpex", "dailyQuotes")
    assert set(env.rows("daily")["market"]) == {"TSE"}
    assert IngestState.load(env.settings).provisional_volume_date == DAY

    env.replay.overrides.clear()
    result = _run(env)
    assert set(env.rows("daily")["market"]) == {"TSE", "OTC"}
    assert "2330" not in result.changed_symbols and "6488" in result.changed_symbols


def test_trading_day_without_data_is_not_ready(env):
    env.replay.overrides["twse/mi_index"] = no_data_payload
    ctx = env.ctx()
    with pytest.raises(UpstreamNotReady):
        prices(ctx, floors=LOW_FLOORS)
    assert ctx.official.last.endpoint == "MI_INDEX"
    assert env.hashes() == {} and IngestState.load(env.settings) == IngestState()


def test_holiday_by_calendar(env):
    _set_calendar(env, DAY, trading=False)
    env.replay.overrides["twse/mi_index"] = no_data_payload
    with pytest.raises(HolidayError):
        _run(env)


def test_holiday_by_weekend(env):
    saturday = date(2026, 12, 19)
    env.now = at(saturday, "14:30")
    env.replay.overrides["twse/mi_index"] = no_data_payload
    with pytest.raises(HolidayError):
        _run(env, saturday)


def test_past_day_without_calendar_needs_all_tables_empty(env):
    env.now = at(date(2026, 12, 22), "09:00")
    env.replay.overrides["twse/mi_index"] = no_data_payload
    ctx = env.ctx()
    with pytest.raises(UpstreamNotReady):  # 上櫃有資料 → 當天有交易
        prices(ctx, floors=LOW_FLOORS)
    assert ctx.official.last.endpoint == "MI_INDEX"  # 探測不影響現場回應
    env.replay.overrides["tpex/daily_quotes"] = _empty_tables
    with pytest.raises(HolidayError):
        _run(env)


def test_past_trading_day_in_calendar_without_data_is_not_ready(env):
    _set_calendar(env, DAY, trading=True)
    env.now = at(date(2026, 12, 22), "09:00")
    env.replay.overrides["twse/mi_index"] = no_data_payload
    env.replay.overrides["tpex/daily_quotes"] = _empty_tables
    with pytest.raises(UpstreamNotReady):
        _run(env)


def test_missing_index_row_is_tolerated_only_while_provisional(env):
    def no_row(payload, _):
        payload["tables"][0]["data"] = payload["tables"][0]["data"][:-1]
        return payload

    env.replay.overrides["tpex/index_inx"] = no_row
    result = _run(env)
    assert result.detail["missing_index"] == ["TPEX"]
    assert set(env.rows("index_daily")["index_id"]) == {"TAIEX", "TAIEX_TRI"}

    env.now = at(date(2026, 12, 22), "09:00")
    with pytest.raises(UpstreamNotReady):
        _run(env)
    assert IngestState.load(env.settings).final_through == DAY  # 價量已是最終值


def test_renamed_column_stops_before_writing(env):
    def rename(payload, _):
        for table in payload["tables"]:
            table["fields"] = ["收盤" if f == "收盤價" else f for f in table.get("fields") or []]
        return payload

    env.replay.overrides["twse/mi_index"] = rename
    ctx = env.ctx()
    with pytest.raises(UpstreamSchemaChanged):
        prices(ctx, floors=LOW_FLOORS)
    assert ctx.official.last.endpoint == "MI_INDEX" and env.hashes() == {}


def test_block_page_is_rate_limited(env):
    env.replay.overrides["tpex/daily_quotes"] = lambda *_: httpx.Response(200, content=b"<html>SECURITY</html>")
    ctx = env.ctx()
    with pytest.raises(RateLimited):
        prices(ctx, floors=LOW_FLOORS)
    assert ctx.official.last.body.startswith(b"<html>")


def test_volume_is_overwritten_by_a_later_same_day_run(env):
    def partial_volume(payload, _):
        table = next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "證券代號")
        next(r for r in table["data"] if r[0] == "2330")[2] = "1,000"
        return payload

    env.replay.overrides["twse/mi_index"] = partial_volume
    _run(env)
    assert env.row("daily", "2330")["volume_shares"] == 1000
    env.replay.overrides.clear()
    result = _run(env)
    assert env.row("daily", "2330")["volume_shares"] == 28_841_692
    assert "2330" in result.changed_symbols


def test_sample_day_has_the_expected_rows(env):
    """兩個市場都依樣本入庫（裁切後列數），避免解析端默默丟列。"""
    _run(env)
    tse_table = next(t for t in load("twse/mi_index/20261221.json")["tables"]
                     if (t.get("fields") or [None])[0] == "證券代號")
    from kstock.adapters.symbols import is_listed_universe

    expected = sum(is_listed_universe(r[0].strip()) for r in tse_table["data"])
    assert env.rows("daily").filter(pl.col("market") == "TSE").height == expected


def test_uses_configured_base_url(test_settings, monkeypatch):
    monkeypatch.delenv("TWSE_BASE_URL", raising=False)  # 環境變數優先於 replace 的值，其他測試可能載入 .env
    env = Env(replace(test_settings, twse_base_url="https://mirror.invalid"))
    seen = []
    original = env.replay.handler

    def spy(request):
        seen.append(request.url.host)
        return original(request)

    env.client = httpx.Client(transport=httpx.MockTransport(spy), timeout=5)
    _run(env)
    assert "mirror.invalid" in seen and "www.twse.com.tw" not in seen
