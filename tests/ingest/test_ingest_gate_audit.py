"""品質閘門（市場×表）、隔離、正本不動，以及每次寫入的 audit 事件。"""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from conftest import make_daily_bars
from ingest_support import DAY, LOW_FLOORS, PREV_DAY, Env, at
from jsonschema import Draft202012Validator

from kstock.ingest.audit import write_audited
from kstock.ingest.daily_prices import prices
from kstock.ingest.gate import FLOORS, check_frame, count_problems
from kstock.obs import QualityGateFailed, setup_logging, shutdown_logging

SCHEMA = Path(__file__).resolve().parents[2] / "contracts" / "log_event.schema.json"


@pytest.fixture
def env(test_settings) -> Env:
    return Env(test_settings)


@pytest.fixture
def events(test_settings):
    """啟用日誌，回傳讀取某分類全部事件的函式。"""
    setup_logging(test_settings, stream=io.StringIO())

    def read(category: str) -> list[dict]:
        files = sorted((test_settings.log_dir / category).glob("*.jsonl"))
        lines = [line for f in files for line in f.read_text(encoding="utf-8").splitlines()]
        validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
        parsed = [json.loads(line) for line in lines]
        for event in parsed:
            validator.validate(event)
        return parsed

    yield read
    shutdown_logging()


def _mutate(symbol: str, column: int, value: str):
    def override(payload, _):
        table = next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "證券代號")
        next(r for r in table["data"] if r[0] == symbol)[column] = value
        return payload

    return override


def _quarantined(env: Env) -> dict[str, int]:
    return {batch.table: batch.rows for batch in env.store.list_quarantine()}


def test_default_floors_follow_the_appendix_counts():
    assert (FLOORS[("daily", "TSE")], FLOORS[("daily", "OTC")]) == (900, 700)


def test_below_absolute_floor_without_official_history(env):
    with pytest.raises(QualityGateFailed):
        prices(env.ctx())  # 裁切樣本遠少於 900 檔
    assert env.hashes() == {} and _quarantined(env)["daily"] > 0
    assert env.replay.count("tpex/daily_quotes") == 0  # 立即停止，現場回應就是失敗的那一個


def test_finmind_rows_are_not_a_baseline(env):
    env.store.write_normalized("daily", make_daily_bars("2330", ["2026-12-18"], [1000.0])
                               .with_columns(pl.lit("finmind").alias("source")))
    with pytest.raises(QualityGateFailed):
        prices(env.ctx())


def test_row_count_against_previous_official_day(env):
    env.now = at(DAY, "09:00")
    prices(env.ctx(PREV_DAY), floors=LOW_FLOORS)
    before = env.hashes()
    env.now = at(DAY, "14:30")

    def drop_rows(payload, _):
        table = next(t for t in payload["tables"] if (t.get("fields") or [None])[0] == "證券代號")
        table["data"] = table["data"][: int(len(table["data"]) * 0.9)]
        return payload

    env.replay.overrides["twse/mi_index"] = drop_rows
    with pytest.raises(QualityGateFailed, match="0.95"):
        prices(env.ctx())  # 有官方前一日時不看絕對下限
    assert env.hashes() == before

    env.replay.overrides.clear()
    prices(env.ctx())
    assert env.rows("daily").height > 0


@pytest.mark.parametrize(("table", "rows", "blocked"), [
    ("institutional", 375, False),  # 2014-12-02 上櫃實際值：只列有法人買賣的證券，檔數會起伏
    ("institutional", 300, True),  # 回應被截斷仍要擋
    ("daily", 408, True),
    ("margin", 408, True),
])
def test_row_count_ratio_depends_on_the_table(table, rows, blocked):
    assert bool(count_problems(table, "OTC", rows, 430)) is blocked


@pytest.mark.parametrize(("column", "value"), [
    (6, "2,100.00"),  # 最高價低於收盤價
    (5, "9,999.00"),  # 開盤價高於最高價（官方來源不放寬）
    (8, "--"),  # 只缺收盤價
    (2, "-1"),  # 負的成交量
])
def test_bad_prices_block_the_market(env, column, value):
    env.replay.overrides["twse/mi_index"] = _mutate("2330", column, value)
    with pytest.raises(QualityGateFailed):
        prices(env.ctx(), floors=LOW_FLOORS)
    assert env.hashes() == {} and _quarantined(env)["daily"] > 0


def test_listed_data_survives_an_otc_gate_failure(env):
    def bad(payload, _):
        row = next(r for r in payload["tables"][0]["data"] if r[0] == "6488")
        row[5] = "1.00"  # 最高價低於開盤
        return payload

    env.replay.overrides["tpex/daily_quotes"] = bad
    with pytest.raises(QualityGateFailed):
        prices(env.ctx(), floors=LOW_FLOORS)
    assert set(env.rows("daily")["market"]) == {"TSE"}


def test_check_frame_rules():
    frame = make_daily_bars("2330", ["2026-12-21"], [10.0]).with_columns(pl.lit("twse").alias("source"))
    assert check_frame("daily", frame, DAY) == []
    off_open = frame.with_columns(pl.lit(99.0).alias("open"))
    assert check_frame("daily", off_open, DAY)
    assert check_frame("daily", off_open.with_columns(pl.lit("finmind").alias("source")), DAY) == []
    no_trade = frame.with_columns([pl.lit(None, dtype=pl.Float64).alias(c) for c in ("open", "high", "low", "close")])
    assert check_frame("daily", no_trade, DAY) == []  # 有量無價
    assert check_frame("daily", frame.with_columns(pl.lit(0.0).alias("close")), DAY)
    assert check_frame("daily", pl.concat([frame, frame]), DAY)  # 鍵重複
    assert check_frame("daily", frame, date(2026, 12, 22))  # 日期不符


def test_every_write_has_an_audit_event(env, events):
    env.now = at(DAY, "14:30")
    prices(env.ctx(), floors=LOW_FLOORS)
    writes = events("audit")
    assert [(e["extra"]["table"], e["source"]) for e in writes] == [
        ("daily", "twse"), ("daily", "tpex"), ("index_daily", "twse"), ("index_daily", "tpex")]
    first = writes[0]
    assert (first["event"], first["trade_date"], first["rows"]) == ("normalized_written", "2026-12-21",
                                                                   first["extra"]["added"])
    assert first["extra"]["date_min"] == first["extra"]["date_max"] == "2026-12-21"
    file = first["extra"]["files"][0]
    assert file["path"].endswith("daily/year=2026/data.parquet")
    assert file["sha256_before"] is None and len(file["sha256_after"]) == 64
    assert {"updated", "blocked", "overridden"} <= set(first["extra"])


def test_gate_failure_is_logged(env, events):
    with pytest.raises(QualityGateFailed):
        prices(env.ctx())
    failed = [e for e in events("quality") if e["event"] == "gate_failed"]
    assert failed and failed[0]["error_type"] == "quality_gate"
    assert failed[0]["extra"]["market"] == "TSE"


def test_write_audited_accepts_a_store(env, events):
    stats = write_audited(env.store, "daily", make_daily_bars())
    assert stats.added == 3
    assert events("audit")[0]["extra"]["added"] == 3
    assert write_audited(env.store, "daily", make_daily_bars().clear()).added == 0
    assert len(events("audit")) == 1
