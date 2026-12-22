"""服務層建置：分塊、meta、增量、失敗隔離。"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, timedelta

import brotli
import polars as pl
import pytest

from kstock.serving import load_meta, load_symbols, rebuild
from kstock.serving import layout
from serving_support import (
    api_validator,
    bars,
    chunk_path,
    chunks_by_part,
    decoded_rows,
    instrument,
    snapshot,
)

TODAY = date(2026, 12, 18)
# 跨 hist（2024 以前）與 tail（2025-01-01 起）；含一列無成交（價格 null、量 0）
DATES = [date(2008, 1, 2), date(2024, 12, 31), date(2025, 1, 2), date(2026, 12, 17), date(2026, 12, 18)]
CLOSE = [50.0, 51.05, None, 1085.0, 1100.0]


@pytest.fixture
def serve(tmp_path):
    return tmp_path / "serve"


@pytest.fixture
def filled(store):
    store.write_normalized("daily", pl.concat([bars("2330", DATES, CLOSE), bars("0050", DATES)]))
    store.write_reference_table(
        "instrument",
        instrument(
            {"symbol": "2330", "name": "台積電", "industry": "半導體業"},
            {"symbol": "0050", "name": "元大台灣50", "industry": "ETF"},
        ),
        ["symbol"],
    )
    return store


def build(store, serve, **kwargs):
    kwargs.setdefault("provisional_volume_date", None)
    kwargs.setdefault("today", TODAY)
    return rebuild(store, serve, **kwargs)


def test_full_rebuild_outputs_match_contracts(filled, serve):
    report = build(filled, serve)
    assert (report.rebuilt, report.skipped, report.failed, report.chunks_written) == (2, 0, (), 4)
    for symbol in ("2330", "0050"):
        meta = load_meta(serve, symbol)
        api_validator("symbol_meta").validate(meta)
        assert meta["data_version"] == filled.data_version()
        assert meta["last_date"] == "2026-12-18"
        assert [c["part"] for c in meta["chunks"]] == ["tail", "hist"]
        for chunk in meta["chunks"]:
            path = chunk_path(serve, chunk)
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            assert (chunk["sha256"], chunk["bytes"]) == (digest, len(content))
            assert path.name == f"{symbol}.{chunk['part']}.{digest[:16]}.kbr"
            assert brotli.decompress(path.with_name(path.name + ".br").read_bytes()) == content
    assert load_meta(serve, "0050")["category"] == "etf"
    assert load_meta(serve, "0050")["tick_rule"] == "etf"
    api_validator("symbol_list").validate(load_symbols(serve))
    assert [name for name, _ in report.largest_chunks] != []
    assert report.duration_seconds >= 0


def test_chunks_equal_duckdb_query_row_by_row(filled, serve, duck):
    build(filled, serve)
    duck.register_views()
    for symbol in ("2330", "0050"):
        expected = duck.query(
            "select date, open, high, low, close, volume_shares::double as volume_shares, turnover_twd "
            f"from daily where symbol = '{symbol}' order by date"
        )
        assert decoded_rows(serve, symbol).to_dicts() == expected.to_dicts()


def test_tail_hist_split_follows_today_year(filled, serve):
    build(filled, serve)
    parts = chunks_by_part(serve, "2330")
    assert (parts["hist"]["first_date"], parts["hist"]["last_date"], parts["hist"]["rows"]) == (
        "2008-01-02",
        "2024-12-31",
        2,
    )
    assert (parts["tail"]["first_date"], parts["tail"]["rows"]) == ("2025-01-02", 3)


def test_old_only_symbol_has_no_tail_and_recent_only_has_no_hist(store, serve):
    store.write_normalized("daily", pl.concat([bars("1111", DATES[:2]), bars("2222", DATES[3:])]))
    build(store, serve)
    assert set(chunks_by_part(serve, "1111")) == {"hist"}
    assert set(chunks_by_part(serve, "2222")) == {"tail"}


def test_rerun_without_changes_writes_nothing(filled, serve):
    build(filled, serve)
    before = snapshot(serve)
    report = build(filled, serve)
    assert (report.rebuilt, report.skipped, report.chunks_written, report.meta_refreshed) == (0, 2, 0, 0)
    assert snapshot(serve) == before


def test_new_row_rebuilds_tail_only_and_refreshes_other_meta_version(filled, serve):
    build(filled, serve)
    old = {s: chunks_by_part(serve, s) for s in ("2330", "0050")}
    old_other_meta = load_meta(serve, "0050")
    filled.write_normalized("daily", bars("2330", [date(2026, 12, 21)], [1110.0]))

    report = build(filled, serve, today=date(2026, 12, 21))

    assert (report.rebuilt, report.skipped, report.chunks_written, report.meta_refreshed) == (1, 1, 1, 1)
    new = chunks_by_part(serve, "2330")
    assert new["hist"] == old["2330"]["hist"]
    assert new["tail"]["url"] != old["2330"]["tail"]["url"]
    other = load_meta(serve, "0050")
    assert other == {**old_other_meta, "data_version": filled.data_version()}


def test_year_rollover_changes_hist(filled, serve):
    build(filled, serve)
    old = chunks_by_part(serve, "2330")
    build(filled, serve, today=date(2027, 1, 4))
    new = chunks_by_part(serve, "2330")
    assert new["hist"]["rows"] == 3 and new["hist"]["url"] != old["hist"]["url"]
    assert new["tail"]["first_date"] == "2026-12-17"


def test_symbols_filter_checks_only_those_but_always_updates_symbol_list(filled, serve):
    build(filled, serve)
    other = load_meta(serve, "0050")
    filled.write_normalized(
        "daily",
        pl.concat([bars("2330", [date(2026, 12, 21)]), bars("0050", [date(2026, 12, 21)]), bars("1101", DATES)]),
    )
    report = build(filled, serve, symbols=["2330"], today=date(2026, 12, 21))
    assert (report.rebuilt, report.skipped, report.meta_refreshed) == (1, 0, 0)
    assert load_meta(serve, "0050") == other
    assert load_meta(serve, "1101") is None
    listed = load_symbols(serve)
    assert [s["symbol"] for s in listed["symbols"]] == ["0050", "1101", "2330"]
    assert listed["data_version"] == filled.data_version()


def test_missing_manifest_forces_full_check(filled, serve):
    report = build(filled, serve, symbols=["2330"])
    assert report.rebuilt == 2
    (serve / "manifest.json").write_text("{broken", encoding="utf-8")
    assert build(filled, serve, symbols=["2330"]).rebuilt == 2


def test_deleted_output_is_rebuilt(filled, serve):
    build(filled, serve)
    path = chunk_path(serve, chunks_by_part(serve, "2330")["hist"])
    path.with_name(path.name + ".br").unlink()
    report = build(filled, serve)
    assert (report.rebuilt, report.skipped) == (1, 1)
    assert path.with_name(path.name + ".br").exists()


def test_provisional_volume_date_only_when_equal_to_last_date(store, serve):
    store.write_normalized("daily", pl.concat([bars("2330", DATES), bars("2222", DATES[:-1])]))
    build(store, serve, provisional_volume_date=TODAY)
    assert load_meta(serve, "2330")["provisional_volume_date"] == "2026-12-18"
    assert load_meta(serve, "2222")["provisional_volume_date"] is None
    api_validator("symbol_meta").validate(load_meta(serve, "2330"))

    urls = chunks_by_part(serve, "2330")
    report = build(store, serve)  # 最終量與暫值相同：分塊不變，只換 meta
    assert (report.rebuilt, report.chunks_written) == (1, 0)
    assert load_meta(serve, "2330")["provisional_volume_date"] is None
    assert chunks_by_part(serve, "2330") == urls


def test_adjust_events_come_from_adj_event_table(filled, serve):
    build(filled, serve)
    filled.write_normalized(
        "adj_event",
        pl.DataFrame(
            {
                "symbol": ["2330", "2330"],
                "ex_date": [date(2026, 12, 17), date(2025, 6, 12)],
                "prev_close": [1080.0, 900.0],
                "ref_price": [1074.0, 895.5],
                "kind": ["cash_dividend", "cash_and_stock"],
                "source": ["twse", "twse"],
            }
        ),
    )
    report = build(filled, serve)
    assert (report.rebuilt, report.chunks_written) == (1, 0)
    meta = load_meta(serve, "2330")
    assert meta["adjust_events"] == [
        {"ex_date": "2025-06-12", "prev_close": 900.0, "ref_price": 895.5, "kind": "cash_and_stock"},
        {"ex_date": "2026-12-17", "prev_close": 1080.0, "ref_price": 1074.0, "kind": "cash_dividend"},
    ]
    api_validator("symbol_meta").validate(meta)
    assert load_meta(serve, "0050")["adjust_events"] == []


def test_adjust_event_after_last_bar_waits_until_that_bar_exists(filled, serve):
    """除權息日的 K 棒還沒入庫時不得先調整，否則前復權最新價 ≠ 真實價。"""
    last = date.fromisoformat((build(filled, serve), load_meta(serve, "2330"))[1]["last_date"])
    ex_date = last + timedelta(days=3)
    filled.write_normalized(
        "adj_event",
        pl.DataFrame(
            {
                "symbol": ["2330"],
                "ex_date": [ex_date],
                "prev_close": [1080.0],
                "ref_price": [1074.0],
                "kind": ["cash_dividend"],
                "source": ["twse"],
            }
        ),
    )
    build(filled, serve)
    assert load_meta(serve, "2330")["adjust_events"] == []
    filled.write_normalized("daily", bars("2330", [ex_date]))
    build(filled, serve)
    assert [e["ex_date"] for e in load_meta(serve, "2330")["adjust_events"]] == [ex_date.isoformat()]


def test_invalid_adjust_event_fails_only_that_symbol(filled, serve):
    build(filled, serve)
    old = load_meta(serve, "2330")
    filled.write_normalized(
        "adj_event",
        pl.DataFrame(
            {
                "symbol": ["2330"],
                "ex_date": [date(2026, 12, 17)],
                "prev_close": [1080.0],
                "ref_price": [0.0],
                "kind": ["cash_dividend"],
                "source": ["twse"],
            }
        ),
    )
    report = build(filled, serve)
    assert [(f.symbol, f.error_type) for f in report.failed] == [("2330", "quality_gate")]
    assert load_meta(serve, "2330") == old


def test_bad_price_keeps_old_chunks_and_others_rebuild(filled, serve, caplog):
    build(filled, serve)
    old_meta = load_meta(serve, "2330")
    filled.write_normalized(
        "daily", pl.concat([bars("2330", [date(2026, 12, 21)], [1.005]), bars("0050", [date(2026, 12, 21)])])
    )
    with caplog.at_level(logging.INFO, logger="kstock.serving"):
        report = build(filled, serve, today=date(2026, 12, 21))

    assert report.rebuilt == 1
    [failure] = report.failed
    assert (failure.symbol, failure.error_type, failure.code) == ("2330", "quality_gate", "not_cent")
    assert load_meta(serve, "2330") == old_meta
    assert all(chunk_path(serve, c).exists() for c in old_meta["chunks"])
    assert load_meta(serve, "0050")["last_date"] == "2026-12-21"
    [record] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert record.name.startswith("kstock.serving")
    assert record.kstock_fields["error_type"] == "quality_gate"
    assert record.kstock_fields["symbol"] == "2330"
    # 失敗的標的不因指紋而被略過：下一輪仍會重試並回報
    assert [f.symbol for f in build(filled, serve, today=date(2026, 12, 21)).failed] == ["2330"]


def test_duplicate_date_fails_that_symbol(store, serve):
    store.write_normalized("daily", bars("0050", DATES))
    target = store.root / "normalized" / "daily" / "year=2026" / "data.parquet"
    pl.concat([pl.read_parquet(target), bars("2330", [TODAY]), bars("2330", [TODAY])]).write_parquet(target)
    report = build(store, serve)
    assert [(f.symbol, f.code) for f in report.failed] == [("2330", "order")]
    assert report.rebuilt == 1
    assert load_meta(serve, "2330") is None


def test_unexpected_error_is_bug_and_meta_is_swapped_after_chunks(filled, serve, monkeypatch, caplog):
    build(filled, serve)
    old_meta = load_meta(serve, "2330")
    filled.write_normalized("daily", pl.concat([bars(s, [date(2026, 12, 21)]) for s in ("2330", "0050")]))
    real_write = layout.write_atomic

    def failing_write(path, data):
        if path.name.startswith("2330.tail.") and path.name.endswith(".br"):
            raise OSError("磁碟已滿")
        real_write(path, data)

    monkeypatch.setattr(layout, "write_atomic", failing_write)
    with caplog.at_level(logging.INFO, logger="kstock.serving"):
        report = build(filled, serve, today=date(2026, 12, 21))

    assert [(f.symbol, f.error_type) for f in report.failed] == [("2330", "bug")]
    assert load_meta(serve, "2330") == old_meta
    assert load_meta(serve, "0050")["last_date"] == "2026-12-21"
    [record] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert record.exc_info and record.kstock_fields["error_type"] == "bug"


def test_vanished_symbol_loses_meta_on_full_rebuild(filled, serve):
    build(filled, serve)
    for year in (2008, 2024, 2025, 2026):
        target = filled.root / "normalized" / "daily" / f"year={year}" / "data.parquet"
        pl.read_parquet(target).filter(pl.col("symbol") != "0050").write_parquet(target)
    build(filled, serve)
    assert load_meta(serve, "0050") is None
    assert [s["symbol"] for s in load_symbols(serve)["symbols"]] == ["2330"]


def test_empty_daily_touches_nothing(store, serve):
    report = build(store, serve)
    assert (report.rebuilt, report.skipped) == (0, 0)
    assert not serve.exists()
    assert load_meta(serve, "2330") is None
    assert load_symbols(serve) is None


def test_load_meta_rejects_path_like_symbol(filled, serve):
    build(filled, serve)
    assert load_meta(serve, "../symbols") is None
    assert load_meta(serve, "9999") is None


def test_single_worker_and_parallel_produce_same_output(filled, tmp_path):
    build(filled, tmp_path / "a", workers=1)
    build(filled, tmp_path / "b", workers=4)
    for name in ("meta/2330.json", "meta/0050.json", "symbols.json"):
        assert json.loads((tmp_path / "a" / name).read_text()) == json.loads((tmp_path / "b" / name).read_text())
