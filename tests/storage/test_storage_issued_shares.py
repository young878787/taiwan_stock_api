"""`issued_shares` 表的登錄、冪等寫入、來源優先序與 DuckDB view。"""

from __future__ import annotations

from datetime import date

import polars as pl

from kstock import models
from kstock.models import schema as s
from kstock.storage.duckdb import DuckStore
from kstock.storage.parquet import ParquetStore

DAY = date(2026, 12, 21)


def _shares(shares: int = 25_930_380_458, source: str = "twse") -> pl.DataFrame:
    return pl.DataFrame(
        {"symbol": ["2330"], "market": ["TSE"], "date": [DAY], "shares_issued": [shares], "source": [source]},
        schema=s.TABLE_DTYPES["issued_shares"],
    )


def test_registered_with_int_shares_and_symbol_date_key():
    assert models
    assert s.TABLES["issued_shares"] == ["symbol", "market", "date", "shares_issued", "source"]
    assert s.TABLE_DTYPES["issued_shares"]["shares_issued"] == pl.Int64
    assert s.TABLE_KEYS["issued_shares"] == ("symbol", "date")
    assert s.TABLE_DATE_COLUMN["issued_shares"] == "date"


def test_write_is_idempotent_and_lower_priority_cannot_overwrite(test_settings):
    store = ParquetStore(settings_=test_settings)
    assert store.write_normalized("issued_shares", _shares()).added == 1
    again = store.write_normalized("issued_shares", _shares())
    assert (again.added, again.updated, again.unchanged) == (0, 0, 1)
    assert store.write_normalized("issued_shares", _shares(1, "finmind")).blocked == 1
    assert store.read_normalized("issued_shares")["shares_issued"].to_list() == [25_930_380_458]


def test_duck_view_is_registered_by_default(test_settings):
    ParquetStore(settings_=test_settings).write_normalized("issued_shares", _shares())
    duck = DuckStore(settings_=test_settings)
    duck.register_views()
    assert duck.query("SELECT shares_issued FROM issued_shares")["shares_issued"].to_list() == [25_930_380_458]
    duck.close()
