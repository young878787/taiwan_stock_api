"""write_normalized 的來源優先序真值表與寫入統計（WP-A1）。"""

import datetime as dt
import hashlib

import polars as pl
import pytest

from conftest import make_daily_bars

from kstock.storage.parquet import ParquetStore

DAY = "2024-01-02"


def _bars(source: str | None, close: float, symbol: str = "2330", day: str = DAY) -> pl.DataFrame:
    return make_daily_bars(symbol, [day], [close]).with_columns(pl.lit(source, dtype=pl.Utf8).alias("source"))


def _row(store: ParquetStore, symbol: str = "2330") -> tuple:
    row = store.read_normalized("daily", symbols=[symbol]).row(0, named=True)
    return row["source"], row["close"]


# (來源, 等級)：同級互相 last-wins，高級蓋低級，低級只能補洞
SOURCES = [("twse", 3), ("tpex", 3), ("twse_openapi", 3), ("finmind", 2), ("shioaji", 1), ("yfinance", 0), ("test", 0), (None, 0)]


@pytest.mark.parametrize("old,old_rank", SOURCES)
@pytest.mark.parametrize("new,new_rank", SOURCES)
def test_priority_truth_table(store: ParquetStore, old, old_rank, new, new_rank):
    store.write_normalized("daily", _bars(old, 100.0))
    stats = store.write_normalized("daily", _bars(new, 200.0))

    if new_rank >= old_rank:
        assert _row(store) == (new, 200.0)
        assert (stats.added, stats.updated, stats.unchanged, stats.blocked) == (0, 1, 0, 0)
    else:
        assert _row(store) == (old, 100.0)
        assert (stats.added, stats.updated, stats.unchanged, stats.blocked) == (0, 0, 0, 1)
    assert stats.overridden == (1 if new_rank > old_rank else 0)


def test_lower_priority_only_fills_holes(store: ParquetStore):
    store.write_normalized("daily", _bars("twse", 100.0))
    batch = pl.concat([_bars("finmind", 101.0), _bars("finmind", 50.0, symbol="0050")])
    stats = store.write_normalized("daily", batch)

    assert (stats.added, stats.updated, stats.unchanged, stats.blocked) == (1, 0, 0, 1)
    assert _row(store) == ("twse", 100.0)
    assert _row(store, "0050") == ("finmind", 50.0)


def test_mixed_batch_resolves_priority_inside_the_batch(store: ParquetStore):
    """同一批內同鍵：先比優先序、同級取後者；每個鍵只計一次。"""
    batch = pl.concat([_bars("twse", 100.0), _bars("finmind", 101.0), _bars("tpex", 102.0), _bars("shioaji", 103.0)])
    stats = store.write_normalized("daily", batch)

    assert _row(store) == ("tpex", 102.0)
    assert (stats.added, stats.updated, stats.unchanged, stats.blocked) == (1, 0, 0, 0)
    assert stats.batch_duplicates == 3


def test_mixed_batch_against_existing(store: ParquetStore):
    store.write_normalized(
        "daily",
        pl.concat([_bars("twse", 1.0, "1101"), _bars("finmind", 2.0, "1102"), _bars("finmind", 3.0, "1103")]),
    )
    stats = store.write_normalized(
        "daily",
        pl.concat([
            _bars("finmind", 9.0, "1101"),  # 被擋
            _bars("twse", 2.0, "1102"),     # 官方覆寫（值同、來源變 → updated）
            _bars("finmind", 3.0, "1103"),  # 完全相同
            _bars("finmind", 4.0, "1104"),  # 新增
        ]),
    )
    assert (stats.added, stats.updated, stats.unchanged, stats.blocked) == (1, 1, 1, 1)
    assert stats.overridden == 1
    assert _row(store, "1101") == ("twse", 1.0)
    assert _row(store, "1102") == ("twse", 2.0)


def test_stats_per_partition(store: ParquetStore):
    first = store.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-02", "2024-01-03"], [1.0, 2.0, 3.0]))
    assert [p.path.parent.name for p in first.partitions] == ["year=2023", "year=2024"]
    part = first.partitions[1]
    assert part.sha256_before is None
    assert part.sha256_after == hashlib.sha256(part.path.read_bytes()).hexdigest()
    assert part.written is True
    assert (part.date_min, part.date_max) == (dt.date(2024, 1, 2), dt.date(2024, 1, 3))
    assert (first.date_min, first.date_max) == (dt.date(2023, 12, 29), dt.date(2024, 1, 3))
    assert first.added == 3 and first.files_written == 2
    assert first.ids == frozenset({"2330"}) and first.sources == frozenset({"test"})

    second = store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [3.5]))
    (part,) = second.partitions
    assert part.sha256_before == first.partitions[1].sha256_after
    assert part.sha256_after == hashlib.sha256(part.path.read_bytes()).hexdigest()
    assert part.sha256_after != part.sha256_before
    assert second.updated == 1


def test_fully_blocked_write_leaves_file_untouched(store: ParquetStore):
    store.write_normalized("daily", _bars("twse", 100.0))
    target = store.normalized_files("daily")[0]
    before = (target.read_bytes(), target.stat().st_mtime_ns)

    stats = store.write_normalized("daily", _bars("finmind", 101.0))

    assert (target.read_bytes(), target.stat().st_mtime_ns) == before
    assert stats.files_written == 0
    assert stats.partitions[0].sha256_before == stats.partitions[0].sha256_after


def test_empty_batch_returns_empty_stats(store: ParquetStore):
    stats = store.write_normalized("daily", make_daily_bars().clear())
    assert stats.partitions == ()
    assert (stats.added, stats.updated, stats.unchanged, stats.blocked, stats.date_min) == (0, 0, 0, 0, None)
