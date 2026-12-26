"""adj_event／calendar／index_daily 三表、鍵與日期欄、值域常數、隔離與資料版本（WP-A1）。"""

import datetime as dt
import json
import os
import re
from pathlib import Path

import polars as pl
import pytest

from conftest import make_daily_bars

from kstock.models import schema as s
from kstock.storage.market import MarketStore

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts" / "api"


def _adj(ex_date: dt.date, source: str = "twse", ref: float = 99.5) -> pl.DataFrame:
    return pl.DataFrame(
        {"symbol": ["2330"], "ex_date": [ex_date], "prev_close": [102.5], "ref_price": [ref], "kind": ["cash_dividend"], "source": [source]},
        schema=s.TABLE_DTYPES["adj_event"],
    )


def _calendar(day: dt.date, market: str = "TSE", trading: bool = True) -> pl.DataFrame:
    return pl.DataFrame(
        {"date": [day], "is_trading_day": [trading], "market": [market], "note": [None], "source": ["twse"]},
        schema=s.TABLE_DTYPES["calendar"],
    )


def _index(day: dt.date, index_id: str = "TAIEX") -> pl.DataFrame:
    return pl.DataFrame(
        {"index_id": [index_id], "date": [day], "open": [22900.0], "high": [23050.0], "low": [22880.0], "close": [23000.0], "source": ["twse"]},
        schema=s.TABLE_DTYPES["index_daily"],
    )


def test_table_definitions():
    assert s.TABLES["adj_event"] == ["symbol", "ex_date", "prev_close", "ref_price", "kind", "source"]
    assert s.TABLES["calendar"] == ["date", "is_trading_day", "market", "note", "source"]
    assert s.TABLES["index_daily"] == ["index_id", "date", "open", "high", "low", "close", "source"]
    for table, columns in s.TABLES.items():
        assert list(s.TABLE_DTYPES[table]) == columns


def test_keys_and_date_columns():
    assert s.TABLE_KEYS == {
        "daily": ("symbol", "date"),
        "hourly": ("symbol", "date"),
        "bars_15m": ("symbol", "date"),
        "institutional": ("symbol", "date"),
        "margin": ("symbol", "date"),
        "adj_event": ("symbol", "ex_date"),
        "calendar": ("date", "market"),
        "index_daily": ("index_id", "date"),
        "instrument": ("symbol",),
        "issued_shares": ("symbol", "date"),
        "monthly_revenue": ("symbol", "date"),
    }
    assert s.TABLE_DATE_COLUMN == {t: ("ex_date" if t == "adj_event" else "date") for t in s.TABLE_KEYS if t != "instrument"}


def test_value_domains():
    assert s.INDEX_IDS == ("TAIEX", "TAIEX_TRI", "TPEX", "TPEX_TRI")
    meta = json.loads((CONTRACTS / "symbol_meta.schema.json").read_text(encoding="utf-8"))
    contract_kinds = meta["properties"]["adjust_events"]["items"]["properties"]["kind"]["enum"]
    assert list(s.ADJ_KINDS) == contract_kinds


@pytest.mark.parametrize(
    "table,first,second",
    [
        ("adj_event", _adj(dt.date(2023, 7, 3)), _adj(dt.date(2024, 7, 3))),
        ("calendar", _calendar(dt.date(2023, 1, 3)), _calendar(dt.date(2024, 1, 2))),
        ("index_daily", _index(dt.date(2023, 1, 3)), _index(dt.date(2024, 1, 2))),
    ],
)
def test_new_tables_partition_read_and_view(store: MarketStore, duck, table, first, second):
    store.write_normalized(table, pl.concat([first, second]))
    assert [p.parent.name for p in store.normalized_files(table)] == ["year=2023", "year=2024"]
    again = store.write_normalized(table, second)
    assert (again.unchanged, again.files_written) == (1, 0)

    date_column = s.TABLE_DATE_COLUMN[table]
    window = store.read_normalized(table, start_date="2024-01-01")
    assert window.height == 1 and window[date_column][0].year == 2024
    assert dict(window.schema) == s.TABLE_DTYPES[table]

    duck.register_views()
    assert duck.query(f"SELECT count(*) AS n FROM {table}")["n"][0] == 2


def test_adj_event_key_and_priority(store: MarketStore):
    day = dt.date(2024, 7, 3)
    store.write_normalized("adj_event", _adj(day, "twse", 99.5))
    stats = store.write_normalized("adj_event", pl.concat([_adj(day, "legacy", 1.0), _adj(dt.date(2024, 10, 1), "legacy")]))
    assert (stats.added, stats.blocked) == (1, 1)
    assert store.read_normalized("adj_event").sort("ex_date")["ref_price"].to_list() == [99.5, 99.5]


def test_calendar_key_includes_market(store: MarketStore):
    day = dt.date(2024, 1, 2)
    store.write_normalized("calendar", pl.concat([_calendar(day, "TSE"), _calendar(day, "OTC")]))
    store.write_normalized("calendar", _calendar(day, "OTC", trading=False))
    df = store.read_normalized("calendar").sort("market")
    assert df["market"].to_list() == ["OTC", "TSE"]
    assert df["is_trading_day"].to_list() == [False, True]


def test_index_daily_key_and_filter(store: MarketStore):
    day = dt.date(2024, 1, 2)
    store.write_normalized("index_daily", pl.concat([_index(day, "TAIEX"), _index(day, "TPEX")]))
    assert store.read_normalized("index_daily", symbols=["TPEX"])["index_id"].to_list() == ["TPEX"]


def test_write_raw_dedups_by_table_key(store: MarketStore):
    for table, frame in (("adj_event", _adj(dt.date(2024, 7, 3))), ("index_daily", _index(dt.date(2024, 1, 2)))):
        store.write_raw("twse", table, frame)
        store.write_raw("twse", table, frame)
        assert store.read_raw("twse", table).height == 1


# ---- quarantine ----
def test_quarantine_write_and_list(store: MarketStore):
    assert store.list_quarantine() == []
    bad = make_daily_bars().drop("source").with_columns(pl.col("close").cast(pl.Utf8))  # 壞資料原樣保存
    path = store.write_quarantine("daily", bad, "20260101-prices-abc")
    assert path == store.root / "quarantine" / "daily" / "20260101-prices-abc.parquet"
    assert pl.read_parquet(path).equals(bad)
    store.write_quarantine("margin", pl.DataFrame({"symbol": ["1"]}), "r2")
    assert [(b.table, b.run_id, b.rows) for b in store.list_quarantine()] == [
        ("daily", "20260101-prices-abc", 3),
        ("margin", "r2", 1),
    ]
    assert store.normalized_files("daily") == []


def test_quarantine_same_run_id_appends(store: MarketStore):
    store.write_quarantine("daily", make_daily_bars("2330"), "run1")
    store.write_quarantine("daily", make_daily_bars("6488").with_columns(note=pl.lit("otc")), "run1")
    (batch,) = store.list_quarantine()
    assert batch.rows == 6
    assert pl.read_parquet(batch.path)["symbol"].unique().sort().to_list() == ["2330", "6488"]


@pytest.mark.parametrize("table,run_id", [("daily", "../x"), ("daily", ""), ("daily", "a/b"), ("../daily", "ok")])
def test_quarantine_rejects_unsafe_names(store: MarketStore, table, run_id):
    with pytest.raises((ValueError, KeyError)):
        store.write_quarantine(table, make_daily_bars(), run_id)


# ---- data_version ----
def _contract_pattern() -> str:
    common = json.loads((CONTRACTS / "common.schema.json").read_text(encoding="utf-8"))
    return common["$defs"]["data_version"]["pattern"]


def test_data_version_none_without_daily(store: MarketStore):
    assert store.data_version() is None


def test_data_version_format_and_content_only(store: MarketStore, tmp_path):
    store.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-03"], [1.0, 2.0]))
    version = store.data_version()
    assert re.fullmatch(_contract_pattern(), version)
    assert version.startswith("2024-01-03+")

    # 同內容、不同 mtime、不同根目錄、不同實例 → 同版本
    for path in store.normalized_files("daily"):
        os.utime(path, ns=(1, 1))
    assert store.data_version() == version
    copy = MarketStore(root=tmp_path / "copy")
    copy.write_normalized("daily", make_daily_bars("2330", ["2023-12-29", "2024-01-03"], [1.0, 2.0]))
    assert copy.data_version() == version


def test_data_version_changes_with_any_canonical_file(store: MarketStore):
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [2.0]))
    first = store.data_version()

    # 未來的休市日不影響「資料最後日期」，但內容變了雜湊要變
    store.write_normalized("calendar", _calendar(dt.date(2027, 1, 1), trading=False))
    second = store.data_version()
    assert second != first and second.startswith("2024-01-03+")

    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [2.5]))
    assert store.data_version() not in (first, second)


def test_data_version_cache_is_invalidated_when_size_and_mtime_are_equal(store: MarketStore):
    """同大小、同 mtime 的內容改動（快取最容易誤判的情況）仍須反映。"""
    store.write_normalized("daily", make_daily_bars("2330", ["2024-01-03"], [2.0]))
    other = store.normalized_dir / "calendar" / "year=2024" / "data.parquet"
    other.parent.mkdir(parents=True)

    def rewrite(content: bytes) -> str:
        other.write_bytes(content)
        os.utime(other, ns=(1, 1))
        return store.data_version()

    assert rewrite(b"a" * 8) != rewrite(b"b" * 8)
