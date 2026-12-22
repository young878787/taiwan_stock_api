"""`kstock.coverage`：小型正本上的覆蓋、缺日、來源、分類、覆寫列數與 S3 比對。"""

from __future__ import annotations

import gzip
import json
from datetime import date

import polars as pl
import pytest

from kstock import coverage
from kstock.backfill_state import Checkpoint, Row, checkpoint_path, ensure_backup
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import now_taipei
from kstock.storage.parquet import ParquetStore

D1, D2, D3, D4 = (date(2015, 3, d) for d in (2, 3, 4, 5))
MARKET_OF = {"twse": "TSE", "tpex": "OTC", "finmind": "TSE"}


def _bars(rows: list[tuple], close: float = 10.0) -> pl.DataFrame:
    """(symbol, date, source[, volume]) → daily 列。"""
    data = [
        {
            "symbol": s, "market": MARKET_OF[src], "date": d, "open": close, "high": close, "low": close,
            "close": close, "volume_shares": rest[0] if rest else 1000, "turnover_twd": 1.0, "trade_count": 1,
            "source": src,
        }
        for s, d, src, *rest in rows
    ]
    return pl.DataFrame(data, schema=TABLE_DTYPES["daily"])


def _simple(table: str, keys: list[tuple]) -> pl.DataFrame:
    """(symbol, date, source) → 法人／融資券列（數值欄填 1）。"""
    schema = TABLE_DTYPES[table]
    data = [{c: {"symbol": s, "date": d, "source": src}.get(c, 1.0) for c in schema} for s, d, src in keys]
    return pl.DataFrame(data, schema=schema)


@pytest.fixture
def settings(test_settings):
    store = ParquetStore(settings_=test_settings)
    # 回補前：只有 FinMind
    store.write_normalized("daily", _bars([("2330", D1, "finmind"), ("2330", D3, "finmind")], close=11.0))
    ensure_backup(test_settings, now_taipei())
    official = [(s, d, "twse") for s in ("2330", "2317") for d in (D1, D2, D4)]
    official += [("8069", d, "tpex") for d in (D1, D2, D4)]
    official += [(s, D4, "twse") for s in ("6488", "2432")]
    official += [(s, d, "twse") for s in ("3018", "1111", "1112") for d in (D1, D4)]
    official += [("1113", D1, "twse")]
    store.write_normalized("daily", _bars(official))
    extra = [(s, D1, "finmind") for s in ("4999", "6488", "2432")]
    extra += [("3018", D2, "finmind"), ("1111", D2, "finmind", 0), ("1112", D2, "finmind"), ("1113", D2, "finmind")]
    store.write_normalized("daily", _bars(extra))
    store.write_normalized("margin", _simple("margin", [("3018", D2, "twse"), ("2330", D1, "twse")]))
    store.write_normalized("institutional", _simple("institutional", [("2330", D1, "twse"), ("8069", D1, "finmind")]))

    manifests = test_settings.data_dir / "universe" / "manifests"
    manifests.mkdir(parents=True)
    (manifests / "delisted_tw_20150101.csv").write_text(
        "symbol,name,delist_date,source\n2432,舊公司,2015-03-03,twse_terminated\n9999,消失,2015-03-03,twse_terminated\n",
        encoding="utf-8",
    )
    (manifests / "tw_seen_20150101.csv").write_text(
        "symbol,name,first_seen,last_seen,n_days\n2330,a,2008-01-02,2026-09-01,1\n2317,b,2008-01-02,2026-09-01,1\n",
        encoding="utf-8",
    )
    audit = test_settings.log_dir / "audit"
    audit.mkdir(parents=True)

    def event(table: str, overridden: int) -> str:
        return json.dumps({"event": "normalized_written", "extra": {"table": table, "overridden": overridden}})

    (audit / "audit-2015-03-06.jsonl").write_text(
        "\n".join([event("daily", 3), event("margin", 4), '{"event": "other"}', "壞行"]) + "\n", encoding="utf-8"
    )
    (audit / "audit-2015-03-01.jsonl.gz").write_bytes(gzip.compress((event("daily", 5) + "\n").encode()))
    Checkpoint(checkpoint_path(test_settings)).set_many(
        [(("daily", "TSE", "2015-03-04"), Row("failed", message="逾時"))], now_taipei()
    )
    return test_settings


@pytest.fixture
def report(settings):
    return coverage.build_report(settings, start=date(2015, 3, 1), end=date(2015, 3, 8))


def _row(report: dict, table: str, market: str) -> dict:
    [row] = [r for r in report["coverage"] if (r["table"], r["market"], r["year"]) == (table, market, 2015)]
    return row


def test_days_rows_and_sources_per_market_year(report):
    tse = _row(report, "daily", "TSE")
    assert (tse["trading_days"], tse["official_days"], tse["missing_days"]) == (4, 3, 1)
    assert tse["expected_rows"] == 15
    assert tse["estimated_rows"] == 2  # 缺日以上市存在區間 manifest 推估
    assert tse["sources"] == {"official": 15, "finmind": 8, "other": 0}
    assert report["missing"]["daily/TSE"] == ["2015-03-04"]
    assert _row(report, "daily", "OTC")["estimated_rows"] is None
    assert report["missing"]["margin/TSE"] == ["2015-03-04", "2015-03-05"]


def test_institutional_market_follows_daily_for_finmind_rows(report):
    tse = _row(report, "institutional", "TSE")
    assert tse["sources"] == {"official": 1, "finmind": 0, "other": 0}
    assert sum(r["sources"]["finmind"] for r in report["coverage"] if r["table"] == "institutional") == 1


def test_overridden_rows_come_from_audit_logs(report):
    assert report["overridden"] == {"daily": 8, "margin": 4}


def test_unlisted_finmind_rows_are_classified_not_removed(report):
    classes = {(r["symbol"]): r["class"] for r in report["unlisted_finmind"]["symbols"]}
    assert classes["4999"].startswith("官方從未列出")
    assert classes["6488"].startswith("興櫃期間")
    assert classes["2432"].startswith("代碼重用")
    assert classes["3018"].startswith("停牌（推定：融資券表仍列出")
    assert classes["1111"].startswith("停牌（推定：零成交")
    assert classes["1112"].startswith("其他")
    assert classes["1113"].startswith("官方最後一筆之後")
    assert "2330" not in classes  # D3 兩市場都沒有官方資料 → 尚未覆蓋，不分類


def test_backup_comparison_counts_differences(report):
    compare = report["compare"]
    assert compare["backup"]
    [row] = [r for r in compare["rows"] if r["date"] == "2015-03-02"]
    assert (row["compared"], row["close_diff"], row["volume_diff"]) == (1, 1, 0)


def test_delisted_presence_gaps_and_checkpoint(report):
    assert report["delisted"] == {"listed": 2, "present": 1, "absent": ["9999"]}
    assert any("revivt" in line or "TWTAUU" in line for line in coverage.build_gaps(date(2008, 1, 1), date(2015, 1, 1)))
    assert report["checkpoint"]["daily/TSE"] == {"failed": 1}
    assert report["bad_units"][0]["period"] == "2015-03-04"


def test_cli_writes_markdown_and_json_without_touching_data(settings, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(coverage, "settings", settings)
    before = {p: p.stat().st_mtime_ns for p in settings.data_dir.rglob("*") if p.is_file()}
    out = tmp_path / "out" / "coverage.md"
    assert coverage.main(["--start", "2015-03-01", "--end", "2015-03-08", "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "daily" in text and "2015-03-04" in text
    assert json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))["overridden"]["daily"] == 8
    assert {p: p.stat().st_mtime_ns for p in settings.data_dir.rglob("*") if p.is_file()} == before
    assert coverage.main(["--start", "2015-03-01", "--end", "2015-03-08"]) == 0
    assert "# 覆蓋率報告" in capsys.readouterr().out


def test_summary_is_compact(report):
    summary = coverage.summarize(report)
    assert summary["totals"]["daily/TSE"]["missing_days"] == 1
    assert summary["totals"]["daily/TSE"]["recent_missing"] == ["2015-03-04"]
    assert "symbols" not in summary["unlisted_finmind"]
    json.dumps(summary)


def test_empty_data_dir_still_reports(test_settings):
    report = coverage.build_report(test_settings, start=date(2015, 3, 1), end=date(2015, 3, 8))
    assert report["coverage"] == [] and report["compare"]["backup"] is None
    assert "# 覆蓋率報告" in coverage.render_markdown(report)


def test_streams_without_any_row_are_still_reported_as_missing(report):
    """整個（表, 市場）沒資料時不能從報告裡消失。"""
    assert _row(report, "margin", "OTC")["missing_days"] == 4
    for index_id in ("TAIEX", "TAIEX_TRI", "TPEX"):
        assert _row(report, "index_daily", index_id)["missing_days"] == 4
