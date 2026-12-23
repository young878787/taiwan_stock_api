"""交易日判定與正本最新日期（排程與狀態快照共用，只讀）。

以 `calendar` 表為準（有 TSE 列就看 TSE）；沒有該日資料時退回「週一至週五」並記一次警告。
`closed` 是臨時停市日（工作回報 `HolidayError` 的日期），優先於日曆表。
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, timedelta

import polars as pl

from kstock.obs import get_logger, log_event
from kstock.storage.parquet import ParquetStore

_LOG = get_logger("scheduler", "calendar")
_MAX_CLOSED_DAYS = 30
_warned: set = set()  # 已警告過的資料根目錄：整個行程只記一次（健康檢查每分鐘建新的 view）


class CalendarView:
    def __init__(self, store: ParquetStore, closed: Collection[date] = ()) -> None:
        self.store = store
        self.closed = frozenset(closed)
        self._signature: tuple | None = None
        self._days: dict[date, bool] = {}

    def _table(self) -> dict[date, bool]:
        stats = [(path, path.stat()) for path in self.store.normalized_files("calendar")]
        signature = tuple((str(path), s.st_ino, s.st_size, s.st_mtime_ns) for path, s in stats)
        if signature != self._signature:
            # TSE 排最後，同一天多個市場時以它為準
            frame = self.store.read_normalized("calendar").sort(pl.col("market") == "TSE")
            self._days = dict(zip(frame["date"].to_list(), frame["is_trading_day"].to_list()))
            self._signature = signature
        return self._days

    def is_trading_day(self, day: date) -> bool:
        return self._is_open(day, self._table())

    def _is_open(self, day: date, table: dict[date, bool]) -> bool:
        if day in self.closed:
            return False
        known = table.get(day)
        if known is not None:
            return known
        if self.store.normalized_dir not in _warned:
            _warned.add(self.store.normalized_dir)
            log_event(_LOG, "WARNING", "calendar_missing", f"calendar 沒有 {day}，退回週一至週五判定", trade_date=day)
        return day.weekday() < 5

    def last_trading_day(self, day: date) -> date | None:
        """`day` 當天或之前最近的交易日；連續 30 天都休市回 None。"""
        table = self._table()
        for offset in range(_MAX_CLOSED_DAYS):
            candidate = day - timedelta(days=offset)
            if self._is_open(candidate, table):
                return candidate
        return None

    def previous_trading_day(self, day: date) -> date | None:
        return self.last_trading_day(day - timedelta(days=1))

    def count_trading_days(self, after: date, until: date) -> int:
        """`(after, until]` 之間的交易日數；`after >= until` 為 0。"""
        table = self._table()
        return sum(self._is_open(after + timedelta(days=n), table) for n in range(1, (until - after).days + 1))


def latest_date(store: ParquetStore, table: str) -> date | None:
    """年分割表的最大日期；只讀最後一個有資料的年度。"""
    for path in reversed(store.normalized_files(table)):
        value = pl.read_parquet(path, columns=["date"], hive_partitioning=False)["date"].max()
        if value is not None:
            return value
    return None
