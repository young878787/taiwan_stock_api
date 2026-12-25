"""決定性輸出、型別／欄序對齊、跨分割讀取（WP-A1）。"""

import datetime as dt

import polars as pl
import pytest

from conftest import adopt_cache, make_daily_bars

from kstock.models.schema import TABLE_DTYPES
from kstock.storage import market
from kstock.storage.market import MarketStore
from kstock.storage.merge import merge_partition


def _snapshot(store: MarketStore, table: str = "daily") -> dict:
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in store.normalized_files(table)}


def _many_bars() -> pl.DataFrame:
    dates = [f"2024-{m:02d}-{d:02d}" for m in (1, 2, 3) for d in range(1, 29)]
    return pl.concat([make_daily_bars(str(s), dates, [float(s % 97 + 1)] * len(dates)) for s in range(2300, 2340)])


def test_rows_are_sorted_by_key(store: MarketStore):
    store.write_normalized("daily", _many_bars().sample(fraction=1.0, shuffle=True, seed=1))
    df = pl.read_parquet(store.normalized_files("daily")[0], hive_partitioning=False)
    assert df.equals(df.sort("symbol", "date"))


def test_same_content_gives_same_bytes_regardless_of_input_order(store: MarketStore, tmp_path):
    other = MarketStore(root=tmp_path / "other")
    store.write_normalized("daily", _many_bars().sample(fraction=1.0, shuffle=True, seed=1))
    other.write_normalized("daily", _many_bars().sample(fraction=1.0, shuffle=True, seed=2))
    assert store.normalized_files("daily")[0].read_bytes() == other.normalized_files("daily")[0].read_bytes()


def test_rewriting_same_content_does_not_touch_the_file(store: MarketStore):
    store.write_normalized("daily", _many_bars())
    before = _snapshot(store)
    stats = store.write_normalized("daily", _many_bars().sample(fraction=0.5, shuffle=True, seed=3))
    assert _snapshot(store) == before
    assert stats.unchanged > 0 and stats.files_written == 0


def test_unsorted_or_reordered_existing_file_is_left_alone(store: MarketStore):
    """既有檔列序、欄序與本實作不同，只要內容沒變就不重寫。"""
    target = store.normalized_dir / "daily" / "year=2024" / "data.parquet"
    target.parent.mkdir(parents=True)
    legacy = _many_bars().sample(fraction=1.0, shuffle=True, seed=4).select(sorted(_many_bars().columns))
    legacy.write_parquet(target)
    adopt_cache(store)
    before = _snapshot(store)
    store.write_normalized("daily", _many_bars())
    assert _snapshot(store) == before


def test_existing_duplicate_keys_are_collapsed():
    bar = make_daily_bars("2330", ["2024-01-02"], [1.0])
    legacy = pl.concat([bar.with_columns(source=pl.lit("twse")), bar.with_columns(source=pl.lit("finmind"))])
    result = merge_partition("daily", legacy, make_daily_bars("2330", ["2024-01-03"], [2.0]), ("symbol", "date"))
    df = result.frame
    assert result.changed and df.height == 2
    assert df.filter(pl.col("date") == dt.date(2024, 1, 2))["source"].to_list() == ["twse"]


def test_integer_and_column_order_are_aligned(store: MarketStore):
    bars = make_daily_bars("2330", ["2024-01-02"], [100.0]).with_columns(
        pl.col("open").cast(pl.Int64), pl.col("volume_shares").cast(pl.Float64)
    )
    store.write_normalized("daily", bars.select(sorted(bars.columns)))
    df = pl.read_parquet(store.normalized_files("daily")[0], hive_partitioning=False)
    assert dict(df.schema) == TABLE_DTYPES["daily"]
    assert df.columns == list(TABLE_DTYPES["daily"])


@pytest.mark.parametrize(
    "column,value",
    [
        ("volume_shares", pl.lit(1.5)),
        ("volume_shares", pl.lit(float("nan"))),
        ("symbol", pl.lit(50)),
        ("close", pl.lit("100")),
        ("date", pl.lit("2024-01-02")),
        ("date", pl.lit(dt.datetime(2024, 1, 2, 9, 0))),
    ],
)
def test_lossy_or_wrong_types_are_rejected(store: MarketStore, column, value):
    bars = make_daily_bars("2330", ["2024-01-02"], [100.0]).with_columns(value.alias(column))
    with pytest.raises(ValueError, match=column):
        store.write_normalized("daily", bars)
    assert store.normalized_files("daily") == []


def test_missing_schema_column_is_rejected(store: MarketStore):
    with pytest.raises(ValueError, match="source"):
        store.write_normalized("daily", make_daily_bars().drop("source"))


def test_null_key_is_rejected(store: MarketStore):
    bars = make_daily_bars().with_columns(symbol=pl.lit(None, dtype=pl.Utf8))
    with pytest.raises(ValueError, match="symbol"):
        store.write_normalized("daily", bars)


def test_unknown_table_is_rejected(store: MarketStore):
    with pytest.raises(KeyError):
        store.write_normalized("nope", make_daily_bars())


def test_extra_columns_are_rejected(store: MarketStore):
    """資料庫的欄位是固定的：schema 外的欄位不能默默丟掉，整批拒寫。"""
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-02"], [1.0]))
    before = _snapshot(store)
    with pytest.raises(ValueError, match="note"):
        store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [2.0]).with_columns(note=pl.lit("x")))
    assert _snapshot(store) == before


def test_bad_partition_leaves_every_file_untouched(store: MarketStore, monkeypatch):
    """任一分割合併失敗時，其他分割也不得先寫出去。"""
    store.write_normalized("daily", make_daily_bars("2330", ["2025-01-02"], [1.0]))
    before, release = _snapshot(store), store.release()

    def broken(table, existing, incoming, keys):
        if incoming["date"].dt.year()[0] == 2025:
            raise ValueError("合併失敗")
        return merge_partition(table, existing, incoming, keys)

    monkeypatch.setattr(market, "merge_partition", broken)
    with pytest.raises(ValueError, match="合併失敗"):
        store.write_normalized("daily", make_daily_bars("2330", ["2024-01-02", "2025-01-03"], [1.0, 2.0]))
    assert _snapshot(store) == before and store.release() == release


def _hourly(year: int, turnover: float | None) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": ["2330"],
            "market": ["TSE"],
            "date": [dt.datetime(year, 1, 2, 9, 0)],
            "open": [1.0],
            "high": [1.0],
            "low": [1.0],
            "close": [1.0],
            "volume_shares": [10],
            "turnover_twd": [turnover],
            "trade_count": [None],
            "source": ["yfinance"],
        }
    )


def test_legacy_null_typed_partitions_stay_readable(store: MarketStore, duck):
    """庫內 hourly 舊檔的 turnover_twd 是 Null 型別；新寫入的年度用 schema 型別後仍要能一起讀。"""
    target = store.normalized_dir / "hourly" / "year=2024" / "data.parquet"
    target.parent.mkdir(parents=True)
    _hourly(2024, None).write_parquet(target)
    adopt_cache(store)
    store.write_normalized("hourly", _hourly(2025, 5.5))

    df = store.read_normalized("hourly").sort("date")
    assert df["turnover_twd"].to_list() == [None, 5.5]
    assert df.schema["turnover_twd"] == pl.Float64

    duck.register_view("hourly")
    out = duck.query("SELECT turnover_twd FROM hourly ORDER BY date")
    assert out["turnover_twd"].to_list() == [None, 5.5]
    assert out.schema["turnover_twd"] == pl.Float64


def test_reference_table_is_deterministic_and_untouched_when_unchanged(store: MarketStore):
    df = pl.DataFrame({"symbol": [str(s) for s in range(1000, 3000)], "name": ["n"] * 2000})
    store.write_reference_table("instrument", df.sample(fraction=1.0, shuffle=True, seed=1), subset=["symbol"])
    before = _snapshot(store, "instrument")
    store.write_reference_table("instrument", df.sample(fraction=0.3, shuffle=True, seed=2), subset=["symbol"])
    assert _snapshot(store, "instrument") == before
    assert pl.read_parquet(store.normalized_files("instrument")[0])["symbol"].is_sorted()


def test_legacy_file_missing_column_or_old_dtype(store: MarketStore):
    """舊檔少一個欄位、整數欄存成浮點：同內容不動檔；要重寫時補欄並轉回 schema 型別。"""
    target = store.normalized_dir / "daily" / "year=2024" / "data.parquet"
    target.parent.mkdir(parents=True)
    bar = make_daily_bars("2330", ["2024-01-02"], [1.0]).with_columns(trade_count=pl.lit(None, dtype=pl.Int64))
    bar.drop("trade_count").with_columns(pl.col("volume_shares").cast(pl.Float64)).write_parquet(target)
    adopt_cache(store)
    before = _snapshot(store)
    assert store.write_normalized("daily", bar).unchanged == 1
    assert _snapshot(store) == before

    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [2.0]))
    df = pl.read_parquet(target, hive_partitioning=False)
    assert dict(df.schema) == TABLE_DTYPES["daily"]
    assert df["trade_count"].to_list() == [None, 10_000]


def test_timezone_aware_hourly_is_rejected(store: MarketStore):
    bars = _hourly(2024, 1.0).with_columns(pl.col("date").dt.replace_time_zone("Asia/Taipei"))
    with pytest.raises(ValueError, match="date"):
        store.write_normalized("hourly", bars)
