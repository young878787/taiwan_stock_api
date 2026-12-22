"""`issued_shares`：每日工作（兩市場入庫、冪等、休市／未公布分類、閘門、稽核、補跑）與
`--official` 回補（一個月一個單位、取該月最後一個已知交易日）。"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest
from ingest_support import DAY, LOW_FLOORS, Env, at, load, no_data_payload
from test_ingest_backfill_official import TRADING, Rig

from conftest import make_daily_bars
from kstock.backfill_official import Options, accept_quarantine
from kstock.backfill_units import TABLES
from kstock.ingest.chips import issued_shares
from kstock.obs import HolidayError, QualityGateFailed, UpstreamNotReady

NEXT = date(2026, 12, 22)
NOV = date(2026, 11, 27)  # 11 月最後一個交易日（11-30 故意設為休市）
MONTHLY = ("issued_shares",)
FLOORS = LOW_FLOORS | {("issued_shares", "TSE"): 1, ("issued_shares", "OTC"): 1}


# ── 每日工作 ──

@pytest.fixture
def env(test_settings) -> Env:
    return Env(test_settings, now=at(NEXT, "08:20"))


def _not_published(*_) -> dict:
    return load("twse/mi_qfiis/20261222.json")


def _closed(*_) -> dict:
    return load("twse/mi_qfiis/20260101.json")


def test_both_markets_past_date_and_idempotent(env):
    result = issued_shares(env.ctx(), floors=FLOORS)
    tse, otc = env.row("issued_shares", "2330"), env.row("issued_shares", "3081")
    assert (tse["market"], tse["source"]) == ("TSE", "twse") and tse["shares_issued"] > 0
    assert (otc["market"], otc["source"], otc["shares_issued"]) == ("OTC", "tpex", 101_869_004)
    assert result.rows == env.rows("issued_shares").height
    assert {"2330", "3081"} <= result.changed_symbols
    before = env.hashes()
    assert issued_shares(env.ctx(), floors=FLOORS).changed_symbols == frozenset()
    assert env.hashes() == before


def test_writes_are_audited(env, caplog):
    with caplog.at_level("INFO"):
        issued_shares(env.ctx(), floors=FLOORS)
    written = [r for r in caplog.records if r.name.startswith("kstock.audit")]
    assert len(written) == 2  # 上市、上櫃各一批


def test_not_published_is_upstream_not_ready(env):
    env.now = at(DAY, "20:33")
    env.replay.overrides["twse/mi_qfiis"] = _not_published
    ctx = env.ctx()
    with pytest.raises(UpstreamNotReady):
        issued_shares(ctx, floors=FLOORS)
    assert ctx.official.last.endpoint == "MI_QFIIS" and env.hashes() == {}


def test_empty_table_on_weekend_is_holiday(env):
    env.replay.overrides["twse/mi_qfiis"] = _closed
    env.replay.overrides["tpex/daily_quotes"] = lambda *_: {"stat": "ok", "tables": [], "date": "20261219"}
    with pytest.raises(HolidayError):
        issued_shares(env.ctx(date(2026, 12, 19)), floors=FLOORS)


def test_otc_not_ready_keeps_listed(env):
    env.replay.overrides["tpex/daily_quotes"] = lambda *_: {"stat": "ok", "tables": [], "date": "20261221"}
    with pytest.raises(UpstreamNotReady):
        issued_shares(env.ctx(), floors=FLOORS)
    assert set(env.rows("issued_shares")["source"]) == {"twse"}


def test_default_floor_quarantines_and_keeps_normalized_untouched(env):
    with pytest.raises(QualityGateFailed):
        issued_shares(env.ctx())
    assert env.rows("issued_shares").height == 0
    assert env.store.list_quarantine()[0].table == "issued_shares"


def test_drop_against_previous_official_day_is_quarantined(env):
    issued_shares(env.ctx(), floors=FLOORS)

    def fewer(payload, _):
        payload["date"] = "20261222"
        payload["data"] = payload["data"][: len(payload["data"]) // 2]
        return payload

    def later(payload, _):
        payload = load("tpex/daily_quotes/20261221.json")
        payload["date"] = "20261222"
        return payload

    env.replay.overrides["twse/mi_qfiis"] = lambda _, count: fewer(load("twse/mi_qfiis/20261221.json"), count)
    env.replay.overrides["tpex/daily_quotes"] = later
    env.now = at(date(2026, 12, 23), "08:20")
    with pytest.raises(QualityGateFailed, match="0.95"):
        issued_shares(env.ctx(NEXT), floors=FLOORS)
    assert env.rows("issued_shares", NEXT).height == 0


def test_missing_report_is_not_silently_skipped(env):
    env.replay.overrides["twse/mi_qfiis"] = no_data_payload
    with pytest.raises(UpstreamNotReady):
        issued_shares(env.ctx(), floors=FLOORS)


# ── 官方回補 ──


@pytest.fixture
def rig(test_settings) -> Rig:
    rig = Rig(test_settings, at(NEXT, "09:00"), TRADING | {NOV, date(2026, 11, 26)})
    rig.floors |= {("issued_shares", "TSE"): 1, ("issued_shares", "OTC"): 1}
    return rig


def _known(rig: Rig, days: list[date]) -> None:
    bars = make_daily_bars("2330", [d.isoformat() for d in days], [500.0] * len(days))
    rig.store.write_normalized("daily", bars.with_columns(pl.lit("finmind").alias("source")))


def _asked(rig: Rig) -> list[tuple[str, str]]:
    return [(endpoint, day) for endpoint, day, _, _ in rig.exchange.calls]


def test_default_tables_include_issued_shares():
    assert "issued_shares" in TABLES and "issued_shares" in Options().tables


def test_one_request_per_market_per_month_on_last_known_trading_day(rig):
    _known(rig, [NOV, date(2026, 12, 18), date(2026, 12, 21)])
    assert rig.run(start=date(2026, 11, 1), end=None, tables=MONTHLY) == 0
    assert sorted(_asked(rig)) == sorted(
        [("MI_QFIIS", "20261127"), ("MI_QFIIS", "20261221"), ("dailyQuotes", "20261127"), ("dailyQuotes", "20261221")]
    )
    for day in (NOV, date(2026, 12, 21)):
        assert set(rig.rows("issued_shares", day)["source"]) == {"twse", "tpex"}
    statuses = rig.statuses()
    assert statuses[("issued_shares", "TSE", "2026-11")] == "done"
    assert statuses[("issued_shares", "OTC", "2026-12")] == "partial"  # 當月未走完，下次重抓
    assert rig.run(start=date(2026, 11, 1), end=None, tables=MONTHLY) == 0
    assert len(rig.exchange.calls) == 4 + 2  # 只重抓未走完的當月


def test_trading_days_learned_from_daily_in_the_same_run_are_used(rig):
    """庫內原本不認得任何日子：先探到 11-30 休市，月單位改用本次認得的最後交易日。"""
    assert rig.run(start=date(2026, 11, 26), end=date(2026, 11, 30), tables=("daily", "issued_shares")) == 0
    assert ("MI_QFIIS", "20261127") in _asked(rig)
    assert rig.rows("issued_shares", NOV).height > 0


def test_no_data_is_a_failure_never_a_silent_holiday(rig):
    assert rig.run(start=date(2026, 11, 1), end=date(2026, 11, 30), tables=MONTHLY) == 3  # 只能猜 11-30
    assert rig.statuses()[("issued_shares", "TSE", "2026-11")] == "failed"
    _known(rig, [NOV])  # 認得交易日之後重跑即補上
    assert rig.run(start=date(2026, 11, 1), end=date(2026, 11, 30), tables=MONTHLY) == 0
    assert rig.statuses()[("issued_shares", "TSE", "2026-11")] == "done"


def test_quarantine_and_manual_accept(rig):
    _known(rig, [NOV])
    rig.floors[("issued_shares", "OTC")] = 10_000
    assert rig.run(start=date(2026, 11, 1), end=date(2026, 11, 30), tables=MONTHLY) == 3
    assert rig.statuses()[("issued_shares", "OTC", "2026-11")] == "quarantined"
    assert accept_quarantine(["2026-11"], settings=rig.settings, out=rig.output.append, clock=rig.clock) == 0
    assert set(rig.rows("issued_shares", NOV)["market"]) == {"TSE", "OTC"}


def test_dry_run_counts_monthly_requests(rig):
    _known(rig, [date(2008, 1, 31), date(2008, 2, 29)])
    assert rig.run(start=date(2008, 1, 1), end=date(2008, 2, 29), tables=MONTHLY, dry_run=True) == 0
    text = "\n".join(rig.output)
    assert "issued_shares/TSE" in text and "上市主機請求：2（" in text and "上櫃主機請求：2（" in text
    assert rig.exchange.calls == []
