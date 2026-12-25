"""行情正本（PostgreSQL）與快取檔（Parquet）：結構一致、無損、寫入中斷後復原、重建與核對。"""

from __future__ import annotations

import datetime as dt
import math
import os

import polars as pl
import pytest
from conftest import adopt_cache, make_daily_bars

from kstock.models.schema import TABLE_DATE_COLUMN, TABLE_DTYPES, TABLE_KEYS
from kstock.storage import market
from kstock.storage.market import CacheNotInDatabase, ConcurrentWrite, MarketStore, Partition
from kstock.storage.market_sql import MARKET_TABLES, read_partition

SQL_TYPES = {
    "text": pl.Utf8,
    "double precision": pl.Float64,
    "bigint": pl.Int64,
    "date": pl.Date,
    "boolean": pl.Boolean,
    "timestamp without time zone": pl.Datetime("us"),
}
DAILY_2024 = Partition("daily", 2024)


def _rows(store: MarketStore, table: str = "daily", year: int = 2024) -> pl.DataFrame:
    with store.database.connection() as conn:
        return read_partition(conn, table, year)


def _consistent(store: MarketStore) -> bool:
    """兩邊內容相同、雜湊相符、資料版本等於由檔案算出的。"""
    states = store.states()
    return (
        store.verify() == []
        and all(market._matches(store.path_of(p), digest) for p, digest in states.items())
        and store.release() == store.data_version()
    )


# ── 結構 ──


@pytest.mark.parametrize("table", MARKET_TABLES)
def test_database_columns_match_the_schema(store, table):
    with store.database.connection() as conn:
        columns = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'market' AND table_name = %s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        keys = conn.execute(
            "SELECT a.attname FROM pg_index i, unnest(i.indkey) WITH ORDINALITY k(n, o), pg_attribute a "
            "WHERE i.indrelid = %s::regclass AND i.indisprimary AND a.attrelid = i.indrelid AND a.attnum = k.n ORDER BY k.o",
            (f"market.{table}",),
        ).fetchall()
    assert {c["column_name"]: SQL_TYPES[c["data_type"]] for c in columns} == TABLE_DTYPES[table]
    assert [c["column_name"] for c in columns] == list(TABLE_DTYPES[table])
    assert tuple(k["attname"] for k in keys) == TABLE_KEYS[table]


def test_values_survive_bit_for_bit(store):
    frame = pl.DataFrame(
        {
            "symbol": ["2330", "00679B", "0050", "1101"],
            "market": ["TSE", None, "", '逗號,"引號"\n換行\\N'],
            "date": [dt.datetime(2026, 1, 5, 9, 0), dt.datetime(2026, 1, 5, 9, 15, 1, 5), dt.datetime(2026, 1, 5), dt.datetime(2026, 1, 6)],
            "open": [0.1 + 0.2, None, -0.0, 1e-300],
            "high": [math.inf, -math.inf, 1.7976931348623157e308, 5e-324],
            "low": [1 / 3, 2 / 3, 123456789.123456789, 1e22],
            "close": [100.0, 1.0, 2.0, 3.0],
            "volume_shares": [2**63 - 1, -1, 0, None],
            "turnover_twd": [None] * 4,
            "complete": [True, False, None, True],
            "source": ["mis", "fugle", None, "mis"],
        },
        schema=TABLE_DTYPES["bars_15m"],
    ).sort("symbol", "date")
    store.write_normalized("bars_15m", frame)
    rows = _rows(store, "bars_15m", 2026)
    assert rows.to_dicts() == frame.to_dicts() and rows.schema == frame.schema
    assert math.copysign(1, rows.filter(pl.col("symbol") == "0050")["open"][0]) == -1
    assert store.verify() == []


@pytest.mark.parametrize("table", MARKET_TABLES)
def test_empty_partition_has_the_right_types(store, table):
    with store.database.connection() as conn:
        assert dict(read_partition(conn, table, 1999).schema) == TABLE_DTYPES[table]


# ── 寫入 ──


def test_both_sides_and_the_release_move_together(store):
    assert store.release() is None
    store.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-03"], [1.0, 2.0]))
    first = store.release()
    assert _consistent(store) and first.startswith("2024-01-03+")
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03", "2024-01-04"], [2.5, 3.0]))
    assert _consistent(store) and store.release() != first
    assert _rows(store)["close"].to_list() == [2.5, 3.0]
    again = store.release()
    stats = store.write_normalized("daily", make_daily_bars("2330", ["2024-01-04"], [3.0]))
    assert (stats.unchanged, stats.files_written) == (1, 0) and store.release() == again


def test_lower_priority_source_cannot_overwrite_the_database(store):
    bar = make_daily_bars("2330", ["2024-01-02"], [100.0])
    store.write_normalized("daily", bar.with_columns(source=pl.lit("twse")))
    stats = store.write_normalized("daily", bar.with_columns(source=pl.lit("finmind"), close=pl.lit(1.0)))
    assert stats.blocked == 1 and _rows(store)["close"].to_list() == [100.0]
    store.write_normalized("daily", bar.with_columns(source=pl.lit("tpex"), close=pl.lit(101.0)))
    assert _rows(store)["close"].to_list() == [101.0] and _consistent(store)


def test_reference_table(store):
    frame = pl.DataFrame({"symbol": ["2330", "0050"], "name": ["台積電", "元大"], "market": ["TSE"] * 2})
    store.write_reference_table("instrument", frame, ["symbol"])
    renamed = frame.with_columns(pl.Series("name", ["台積電", "元大台灣50"]))
    store.write_reference_table("instrument", renamed, ["symbol"])
    assert _rows(store, "instrument", 0)["name"].to_list() == ["元大台灣50", "台積電"]
    assert store.verify() == []
    with pytest.raises(ValueError, match="鍵"):
        store.write_reference_table("instrument", frame, ["name"])


# ── 中斷：在四個步驟之間各停一次 ──


class Crash(BaseException):
    """模擬程序被終止：一般的 except Exception 攔不到。"""


def _crash(*_args, **_kwargs):
    raise Crash


def _write_second_batch(store: MarketStore) -> None:
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03", "2025-01-02"], [9.0, 10.0]))


@pytest.mark.parametrize(
    ("step", "target", "committed"),
    [
        ("①→②", (market, "stage_parquet"), False),
        ("②→③", (market, "_write_release"), False),  # 交易已開始但沒提交
        ("③→④", (market.os, "replace"), True),
    ],
)
def test_interrupted_write_recovers(store, test_settings, monkeypatch, step, target, committed):
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-02", "2024-01-03"], [1.0, 2.0]))
    before = store.release()
    with monkeypatch.context() as patch:
        patch.setattr(*target, _crash)
        with pytest.raises(Crash):
            _write_second_batch(store)

    restarted = MarketStore(settings_=test_settings)
    recovered = restarted.recover()
    assert recovered == ([DAILY_2024, Partition("daily", 2025)] if committed else [])
    assert _consistent(restarted), step
    assert (restarted.release() != before) is committed
    assert restarted.read_normalized("daily").height == (3 if committed else 2)
    _write_second_batch(restarted)  # 重跑收斂到同一個結果
    assert _consistent(restarted) and restarted.read_normalized("daily")["close"].to_list() == [1.0, 9.0, 10.0]


def test_interrupted_between_two_file_replacements(store, monkeypatch):
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [2.0]))
    calls, original = [], os.replace

    def second_fails(source, target):
        calls.append(target)
        if len(calls) == 2:
            raise Crash
        original(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(market.os, "replace", second_fails)
        with pytest.raises(Crash):
            _write_second_batch(store)
    # 不必重啟：下一次寫入前就會發現並重建
    store.write_normalized("daily", make_daily_bars("2317", ["2024-01-02"], [5.0]))
    assert _consistent(store) and store.read_normalized("daily").height == 3


def test_killed_process_leaves_a_temporary_file(store):
    store.write_normalized("daily", make_daily_bars())
    leftover = store.path_of(DAILY_2024).with_name("data.parquet.tmp.99999")
    leftover.write_bytes(b"half")
    version = store.data_version()
    assert version == store.release(), "暫存檔不得影響資料版本"
    assert store.recover() == [] and not leftover.exists()


# ── 重建與核對 ──


def test_missing_or_damaged_cache_is_rebuilt(store):
    store.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-03"], [1.0, 2.0]))
    good = {p: store.path_of(p).read_bytes() for p in store.states()}
    store.path_of(DAILY_2024).unlink()
    store.path_of(Partition("daily", 2023)).write_bytes(b"PAR1 damaged")
    assert store.recover() == [Partition("daily", 2023), DAILY_2024]
    assert {p: store.path_of(p).read_bytes() for p in store.states()} == good, "重建出逐位元組相同的檔案"


def test_rebuild_selects_by_table_and_year(store):
    store.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-03"], [1.0, 2.0]))
    store.write_reference_table("instrument", pl.DataFrame({"symbol": ["2330"]}), ["symbol"])
    assert store.rebuild("daily", 2024) == [DAILY_2024]
    assert store.rebuild("daily") == [Partition("daily", 2023), DAILY_2024]
    assert len(store.rebuild()) == 3 and store.rebuild("margin") == []


def test_verify_reports_content_that_differs(store):
    store.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-03"], [1.0, 2.0]))
    with store.database.connection() as conn:  # 有人繞過程式改了資料庫
        conn.execute("UPDATE market.daily SET close = 3 WHERE date = '2024-01-03'")
    assert store.verify() == [DAILY_2024]


def test_files_unknown_to_the_database_are_never_overwritten(store):
    """還沒移轉就啟動：空資料庫不得把既有的 Parquet 蓋掉或當成不存在。"""
    target = store.path_of(DAILY_2024)
    target.parent.mkdir(parents=True)
    make_daily_bars().write_parquet(target)
    before = target.read_bytes()
    for action in (store.recover, lambda: store.write_normalized("daily", make_daily_bars("2317"))):
        with pytest.raises(CacheNotInDatabase, match="daily 2024"):
            action()
    assert target.read_bytes() == before
    adopt_cache(store)
    store.write_normalized("daily", make_daily_bars("2317"))
    assert store.read_normalized("daily").height == 6


def test_second_writer_is_detected(store, test_settings, monkeypatch):
    """合併之後、提交之前被別人寫過：這一批的合併結果已經過時，不得寫入。"""
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-02"], [1.0]))
    other, original = MarketStore(settings_=test_settings), market.stage_parquet

    def interleave(frame, target):
        monkeypatch.setattr(market, "stage_parquet", original)
        other.write_normalized("daily", make_daily_bars("2317", ["2024-01-02"], [7.0]))
        return original(frame, target)

    monkeypatch.setattr(market, "stage_parquet", interleave)
    with pytest.raises(ConcurrentWrite, match="daily 2024"):
        store.write_normalized("daily", make_daily_bars("2454", ["2024-01-02"], [8.0]))
    assert _consistent(store) and set(store.read_normalized("daily")["symbol"]) == {"2330", "2317"}


def test_every_dated_table_has_a_date_index(store):
    with store.database.connection() as conn:
        indexes = conn.execute("SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = 'market'").fetchall()
    for table, column in TABLE_DATE_COLUMN.items():
        assert any(i["tablename"] == table and f"({column}" in i["indexdef"] for i in indexes), table
