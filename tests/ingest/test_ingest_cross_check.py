"""`cross_check`：重抓官方表覆寫更正、差異報告。"""

from __future__ import annotations

import io
import json
from datetime import date

import polars as pl
import pytest
from conftest import forget_rows, make_daily_bars
from ingest_support import DAY, LOW_FLOORS, Env, at

from kstock.ingest.chips import institutional, margin
from kstock.ingest.daily_prices import prices
from kstock.ingest.job import IngestState
from kstock.ingest.reconcile import cross_check
from kstock.obs import UpstreamNotReady, setup_logging, shutdown_logging

NEXT_DAY = date(2026, 12, 22)


@pytest.fixture
def env(test_settings) -> Env:
    """DAY 的資料已由各工作入庫（價量仍是暫值），現在是次一交易日 08:00。"""
    env = Env(test_settings)
    prices(env.ctx(), floors=LOW_FLOORS)
    institutional(env.ctx(), floors=LOW_FLOORS)
    margin(env.ctx(), floors=LOW_FLOORS)
    env.replay.calls.clear()
    env.now = at(NEXT_DAY, "08:00")
    return env


def _run(env: Env):
    return cross_check(env.ctx(), floors=LOW_FLOORS)


def _report(env: Env) -> dict:
    return json.loads((env.settings.data_dir / "quality" / f"cross_check-{DAY}.json").read_text(encoding="utf-8"))


def _revise_volume(payload, _):
    table = next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "證券代號")
    next(r for r in table["data"] if r[0] == "2330")[2] = "28,841,999"
    return payload


def test_no_difference(env):
    result = _run(env)
    assert dict(result.detail) == {
        "mismatch": 0, "official_conflicts": 0, "added": 0,
        "report": str(env.settings.data_dir / "quality" / f"cross_check-{DAY}.json")}
    assert result.changed_symbols == frozenset()
    assert set(_report(env)) == {"date", "run_id", "official", "missing_upstream", "added"}
    assert _report(env)["official"] == []
    assert IngestState.load(env.settings) == IngestState(final_through=DAY)


def test_official_revision_overwrites_and_is_counted(env):
    env.replay.overrides["twse/mi_index"] = _revise_volume
    result = _run(env)
    assert env.row("daily", "2330")["volume_shares"] == 28_841_999
    assert (result.detail["mismatch"], result.detail["official_conflicts"]) == (1, 1)
    assert result.changed_symbols == frozenset({"2330"})
    assert _report(env)["official"] == [{
        "table": "daily", "market": "TSE", "symbol": "2330", "old_source": "twse",
        "fields": {"volume_shares": {"old": 28_841_692, "new": 28_841_999}}}]


def test_conflict_with_an_unofficial_row_is_overridden(env):
    row = env.rows("daily").filter(pl.col("symbol") == "2330")
    forget_rows(env.store, "daily", "2330")
    env.store.write_normalized("daily", row.with_columns(
        pl.lit("legacy").alias("source"), pl.lit(2190.0).alias("close")))
    result = _run(env)
    assert env.row("daily", "2330")["source"] == "twse" and env.row("daily", "2330")["close"] == 2195.0
    assert result.detail["official_conflicts"] == 1
    assert _report(env)["official"][0]["old_source"] == "legacy"


def test_data_conflict_is_logged(env):
    setup_logging(env.settings, stream=io.StringIO())
    try:
        env.replay.overrides["twse/mi_index"] = _revise_volume
        _run(env)
    finally:
        shutdown_logging()
    text = "".join(f.read_text(encoding="utf-8") for f in (env.settings.log_dir / "quality").glob("*.jsonl"))
    assert '"data_conflict"' in text


def test_same_day_is_refused(env):
    env.now = at(DAY, "22:00")
    with pytest.raises(UpstreamNotReady):
        _run(env)
    assert env.replay.calls == []


def test_new_rows_are_not_conflicts(env):
    env.store.write_normalized("daily", make_daily_bars("1101", ["2026-12-18"], [30.0]))
    forget_rows(env.store, "daily", "2330")
    result = _run(env)
    assert result.detail["official_conflicts"] == 0 and result.detail["added"] == 1
    assert result.changed_symbols == frozenset({"2330"})
