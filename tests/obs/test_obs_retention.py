"""保留期（D12）：7 天後 gzip、依分類刪除、audit／alert 永久、payloads 90 天、磁碟剩餘空間。"""

from __future__ import annotations

import gzip
import os
from datetime import date, datetime, timedelta

import pytest

from kstock.obs import TAIPEI
from kstock.obs.retention import RETENTION_DAYS, disk_free_gb, run_retention

TODAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 3, 0, tzinfo=TAIPEI)


def put(root, category, age, content="x\n", suffix=".jsonl"):
    day = TODAY - timedelta(days=age)
    path = root / category / f"{category}-{day.isoformat()}{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode()
    path.write_bytes(gzip.compress(data) if suffix.endswith(".gz") else data)
    return path


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_retention_table_matches_design():
    assert RETENTION_DAYS == {
        "scheduler": 90,
        "ingest": 90,
        "quality": 365,
        "serving": 30,
        "api": 30,
        "backtest": 90,
        "shioaji": 30,
        "audit": None,
        "alert": None,
    }


def test_compress_after_seven_days(tmp_path):
    keep = put(tmp_path, "ingest", 7)
    old = put(tmp_path, "ingest", 8, content="舊事件\n")
    result = run_retention(tmp_path, now=NOW)
    assert keep.exists() and not old.exists()
    gz = old.with_name(old.name + ".gz")
    assert gzip.decompress(gz.read_bytes()).decode() == "舊事件\n"
    assert result.compressed == [gz] and result.deleted == []


@pytest.mark.parametrize("category", [c for c, days in RETENTION_DAYS.items() if days])
def test_delete_after_category_retention(tmp_path, category):
    days = RETENTION_DAYS[category]
    kept = put(tmp_path, category, days, suffix=".jsonl.gz")
    gone = put(tmp_path, category, days + 1, suffix=".jsonl.gz")
    gone_plain = put(tmp_path, category, days + 2)
    result = run_retention(tmp_path, now=NOW)
    assert kept.exists() and not gone.exists() and not gone_plain.exists()
    assert not gone_plain.with_name(gone_plain.name + ".gz").exists()
    assert sorted(result.deleted) == sorted([gone, gone_plain])


@pytest.mark.parametrize("category", ["audit", "alert"])
def test_permanent_categories_only_compressed(tmp_path, category):
    old = put(tmp_path, category, 4000, content="a\n")
    result = run_retention(tmp_path, now=NOW)
    assert result.deleted == []
    assert names(old.parent) == [old.name + ".gz"]


def test_late_lines_are_appended_to_existing_archive(tmp_path):
    put(tmp_path, "audit", 10, content="first\n", suffix=".jsonl.gz")
    late = put(tmp_path, "audit", 10, content="late\n")
    run_retention(tmp_path, now=NOW)
    archive = late.with_name(late.name + ".gz")
    assert gzip.decompress(archive.read_bytes()).decode() == "first\nlate\n"
    assert names(late.parent) == [archive.name]


def test_unknown_files_untouched(tmp_path):
    other = tmp_path / "ingest" / "notes.txt"
    other.parent.mkdir(parents=True)
    other.write_text("x")
    stray = put(tmp_path, "custom", 400)
    run_retention(tmp_path, now=NOW)
    assert other.exists() and stray.exists()


def test_payload_retention_by_mtime(tmp_path):
    def payload(run_id, age):
        path = tmp_path / "payloads" / run_id / "twse-MI_INDEX.json.gz"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x")
        stamp = (NOW - timedelta(days=age)).timestamp()
        os.utime(path, (stamp, stamp))
        return path

    kept, gone = payload("r-new", 89), payload("r-old", 91)
    result = run_retention(tmp_path, now=NOW)
    assert kept.exists() and not gone.parent.exists()
    assert result.deleted == [gone]


def test_missing_log_dir_is_noop(tmp_path):
    result = run_retention(tmp_path / "nope", now=NOW)
    assert (result.compressed, result.deleted) == ([], [])
    assert not (tmp_path / "nope").exists()


def test_disk_free_gb(tmp_path):
    assert disk_free_gb(tmp_path / "not" / "yet") > 0
