"""舊分塊保留 7 天後才刪（瀏覽器可能剛拿到舊 meta）。"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from kstock.obs import TAIPEI
from kstock.serving import load_meta, rebuild
from kstock.serving import layout
from serving_support import bars, chunk_path, chunks_by_part

START = datetime(2026, 12, 18, 14, 30, tzinfo=TAIPEI)


@pytest.fixture
def clock(monkeypatch):
    now = [START]
    monkeypatch.setattr(layout, "now_taipei", lambda: now[0])
    return now


def build(store, serve):
    return rebuild(store, serve, provisional_volume_date=None, today=date(2026, 12, 18))


def files_of(serve, chunk):
    path = chunk_path(serve, chunk)
    return path, path.with_name(path.name + ".br")


def test_replaced_chunk_survives_seven_days(store, tmp_path, clock):
    serve = tmp_path / "serve"
    store.write_normalized("daily", bars("2330", [date(2026, 12, 17)], [10.0]))
    build(store, serve)
    old = files_of(serve, chunks_by_part(serve, "2330")["tail"])
    store.write_normalized("daily", bars("2330", [date(2026, 12, 18)], [11.0]))

    assert build(store, serve).removed_chunks == 0
    clock[0] = START + timedelta(days=7)
    assert build(store, serve).removed_chunks == 0
    assert all(p.exists() for p in old)
    clock[0] = START + timedelta(days=7, seconds=1)
    assert build(store, serve).removed_chunks == 1
    assert not any(p.exists() for p in old)
    assert all(p.exists() for p in files_of(serve, chunks_by_part(serve, "2330")["tail"]))


def test_reverted_content_is_unretired(store, tmp_path, clock):
    serve = tmp_path / "serve"
    store.write_normalized("daily", bars("2330", [date(2026, 12, 18)], [10.0]))
    build(store, serve)
    original = load_meta(serve, "2330")["chunks"][0]
    store.write_normalized("daily", bars("2330", [date(2026, 12, 18)], [11.0]))
    build(store, serve)
    clock[0] = START + timedelta(days=3)
    store.write_normalized("daily", bars("2330", [date(2026, 12, 18)], [10.0]))
    build(store, serve)
    assert load_meta(serve, "2330")["chunks"][0] == original
    clock[0] = START + timedelta(days=30)
    build(store, serve)
    assert all(p.exists() for p in files_of(serve, original))


def test_lost_manifest_never_deletes_chunks_referenced_by_meta(store, tmp_path, clock):
    serve = tmp_path / "serve"
    store.write_normalized("daily", bars("2330", [date(2026, 12, 17)], [10.0]))
    build(store, serve)
    referenced = files_of(serve, load_meta(serve, "2330")["chunks"][0])
    # 新資料壞掉（非分）：manifest 遺失後這檔沒有指紋紀錄，只剩 meta 指著舊分塊
    store.write_normalized("daily", bars("2330", [date(2026, 12, 18)], [1.005]))
    (serve / "manifest.json").unlink()
    build(store, serve)
    clock[0] = START + timedelta(days=30)
    build(store, serve)
    assert all(p.exists() for p in referenced)
