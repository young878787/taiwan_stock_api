"""`institutional`、`margin`、`refresh_calendar`。"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from ingest_support import DAY, LOW_FLOORS, PREV_DAY, Env, at, no_data_payload

from kstock.ingest.chips import institutional, margin
from kstock.ingest.trading_calendar import refresh_calendar, require_trading_day
from kstock.obs import HolidayError, QualityGateFailed, UpstreamNotReady


@pytest.fixture
def env(test_settings) -> Env:
    return Env(test_settings, now=at(DAY, "21:30"))


def _empty_tables(payload, _):
    for table in payload["tables"]:
        table["data"] = []
    return payload


def test_institutional_both_markets_and_idempotent(env):
    result = institutional(env.ctx(), floors=LOW_FLOORS)
    tse, otc = env.row("institutional", "2330"), env.row("institutional", "6488")
    assert (tse["foreign_buy"], tse["dealer_sell"], tse["source"]) == (20_843_500, 72_739, "twse")
    assert (otc["foreign_buy"], otc["dealer_buy"], otc["source"]) == (3_886_435, 302_133, "tpex")
    assert result.rows == env.rows("institutional").height
    assert {"2330", "6488"} <= result.changed_symbols
    before = env.hashes()
    assert institutional(env.ctx(), floors=LOW_FLOORS).changed_symbols == frozenset()
    assert env.hashes() == before


def test_margin_both_markets(env):
    margin(env.ctx(), floors=LOW_FLOORS)
    assert env.row("margin", "2330")["margin_balance"] == 27_413_000
    assert env.row("margin", "6488")["short_cover"] == 14_000


@pytest.mark.parametrize(("job", "table"), [(institutional, "institutional"), (margin, "margin")])
def test_default_floor_and_previous_day_baseline(env, job, table):
    with pytest.raises(QualityGateFailed):
        job(env.ctx())
    assert env.rows(table).height == 0
    job(env.ctx(PREV_DAY), floors=LOW_FLOORS)
    job(env.ctx())  # 有官方前一日 → 以 0.95 倍為準，裁切樣本兩日列數相同
    assert env.rows(table).height > 0


@pytest.mark.parametrize(("job", "folder", "endpoint"), [
    (institutional, "twse/t86", "T86"), (margin, "twse/mi_margn", "MI_MARGN"),
])
def test_listed_not_ready(env, job, folder, endpoint):
    env.replay.overrides[folder] = no_data_payload
    ctx = env.ctx()
    with pytest.raises(UpstreamNotReady):
        job(ctx, floors=LOW_FLOORS)
    assert ctx.official.last.endpoint == endpoint and env.hashes() == {}


@pytest.mark.parametrize(("job", "folder", "table"), [
    (institutional, "tpex/insti_daily", "institutional"), (margin, "tpex/margin_balance", "margin"),
])
def test_otc_not_ready_keeps_listed(env, job, folder, table):
    env.replay.overrides[folder] = _empty_tables
    with pytest.raises(UpstreamNotReady):
        job(env.ctx(), floors=LOW_FLOORS)
    assert set(env.rows(table)["source"]) == {"twse"}


def test_past_unknown_day_with_all_tables_empty_is_holiday(env):
    env.now = at(date(2026, 12, 22), "09:00")
    env.replay.overrides["twse/t86"] = no_data_payload
    env.replay.overrides["tpex/daily_quotes"] = _empty_tables
    with pytest.raises(HolidayError):
        institutional(env.ctx(), floors=LOW_FLOORS)


def test_institutional_before_2012_uses_the_three_split_tables(env):
    env.now = at(date(2026, 12, 22), "09:00")
    env.replay.overrides["tpex/insti_daily"] = lambda *_: {"stat": "ok", "tables": [], "date": "20080102"}
    day = date(2008, 1, 2)
    with pytest.raises(UpstreamNotReady):  # 上櫃法人 2014-12 以前官方沒有
        institutional(env.ctx(day), floors=LOW_FLOORS)
    assert env.row("institutional", "2887", day)["foreign_buy"] == 10_497_000
    assert env.replay.count("twse/t86") == 0


def test_refresh_calendar(env):
    result = refresh_calendar(env.ctx(), 2026)
    frame = env.store.read_normalized("calendar")
    assert result.rows == frame.height == 365 * 2
    tse = frame.filter(pl.col("market") == "TSE").sort("date")
    assert tse.drop("market").equals(frame.filter(pl.col("market") == "OTC").sort("date").drop("market"))
    by_day = {r["date"]: r for r in tse.to_dicts()}
    assert by_day[date(2026, 1, 2)]["is_trading_day"]  # 「開始交易日」是交易日
    assert not by_day[date(2026, 1, 1)]["is_trading_day"]
    assert not by_day[date(2026, 2, 12)]["is_trading_day"]  # 僅結算交割
    assert not by_day[date(2026, 12, 19)]["is_trading_day"]  # 週六
    assert by_day[DAY]["is_trading_day"] and by_day[DAY]["source"] == "twse"
    assert by_day[date(2026, 12, 25)]["note"] == "行憲紀念日"
    before = env.hashes()
    refresh_calendar(env.ctx(), 2026)
    assert env.hashes() == before


def test_refresh_calendar_rejects_another_year(env):
    env.replay.overrides["twse/holiday_schedule"] = lambda *_: {
        "stat": "ok", "date": "20270101", "fields": ["日期", "名稱", "說明"], "data": [["2027-01-01", "元旦", ""]]}
    with pytest.raises(UpstreamNotReady):
        refresh_calendar(env.ctx(), 2026)
    assert env.hashes() == {}


def test_weekday_holiday_is_recognised_even_when_calendar_is_empty(env):
    """2026-12-25（週五，行憲紀念日）：日曆空白時先補抓，當天只發一次日曆請求就判為休市。"""
    with pytest.raises(HolidayError):
        require_trading_day(env.ctx(date(2026, 12, 25)))
    require_trading_day(env.ctx(DAY))  # 已有日曆：交易日放行，不再請求
    assert [folder for folder, _ in env.replay.calls] == ["twse/holiday_schedule"]


def test_calendar_refresh_failure_does_not_block_prices(env, caplog):
    env.replay.overrides["twse/holiday_schedule"] = lambda *_: b"<html>blocked</html>"
    require_trading_day(env.ctx(DAY))
    assert "calendar_refresh_failed" in [getattr(r, "kstock_fields", {}).get("event") for r in caplog.records]
