from __future__ import annotations

from datetime import date

import polars as pl

from kstock.storage.parquet import ParquetStore
from kstock.update import latest_dates, pending_ranges, run_update
from conftest import make_daily_bars


class FakeAdapter:
    name = "fake"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def get_daily_bars(self, symbol, start, end):
        self.calls.append((symbol, start, end))
        return make_daily_bars(symbol, dates=["2024-01-08", "2024-01-09"], prices=[600.0, 601.0])


def test_pending_ranges_starts_day_after_latest():
    last = {"2330": date(2024, 1, 4)}
    assert pending_ranges(["2330", "9999"], last, date(2024, 1, 10)) == [("2330", "2024-01-05", "2024-01-10")]
    assert pending_ranges(["2330"], last, date(2024, 1, 4)) == []


def test_run_update_fills_gap_idempotently(store: ParquetStore):
    store.write_normalized("daily", make_daily_bars("2330"))
    assert latest_dates(store, "daily") == {"2330": date(2024, 1, 4)}
    ad = FakeAdapter()
    for _ in range(2):  # 重跑冪等：列數不增
        run_update(["2330"], ("daily",), end=date(2024, 1, 10), sleep_seconds=0, adapter=ad, store=store)
    df = store.read_normalized("daily")
    assert df.height == 5 and df["date"].max() == date(2024, 1, 9)
    assert ad.calls[0] == ("2330", "2024-01-05", "2024-01-10")
    assert not list(store.normalized_dir.rglob("*.tmp.*"))
