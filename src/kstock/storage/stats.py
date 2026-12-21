"""寫入統計：供呼叫端寫 audit 日誌（storage 本身不寫日誌）。"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PartitionStats:
    """一個分割檔的寫入結果。

    計數以本批不重複的鍵為單位；``date_min``／``date_max``、``ids``、``sources`` 描述本批落在此分割的資料。
    """

    path: Path
    added: int
    updated: int
    unchanged: int
    blocked: int
    overridden: int
    batch_duplicates: int
    sha256_before: str | None  # None ＝ 原本沒有檔案
    sha256_after: str
    date_min: dt.date | dt.datetime
    date_max: dt.date | dt.datetime
    ids: frozenset[str]  # 非日期鍵欄的值：symbol／index_id／market
    sources: frozenset[str]

    @property
    def written(self) -> bool:
        return self.sha256_before != self.sha256_after


@dataclass(frozen=True)
class WriteStats:
    """``write_normalized`` 的回傳值；彙總屬性涵蓋所有分割。"""

    table: str
    partitions: tuple[PartitionStats, ...] = ()

    @property
    def added(self) -> int:
        return sum(p.added for p in self.partitions)

    @property
    def updated(self) -> int:
        return sum(p.updated for p in self.partitions)

    @property
    def unchanged(self) -> int:
        return sum(p.unchanged for p in self.partitions)

    @property
    def blocked(self) -> int:
        return sum(p.blocked for p in self.partitions)

    @property
    def overridden(self) -> int:
        return sum(p.overridden for p in self.partitions)

    @property
    def batch_duplicates(self) -> int:
        return sum(p.batch_duplicates for p in self.partitions)

    @property
    def files_written(self) -> int:
        return sum(p.written for p in self.partitions)

    @property
    def date_min(self) -> dt.date | dt.datetime | None:
        return min((p.date_min for p in self.partitions), default=None)

    @property
    def date_max(self) -> dt.date | dt.datetime | None:
        return max((p.date_max for p in self.partitions), default=None)

    @property
    def ids(self) -> frozenset[str]:
        return frozenset().union(*(p.ids for p in self.partitions))

    @property
    def sources(self) -> frozenset[str]:
        return frozenset().union(*(p.sources for p in self.partitions))


@dataclass(frozen=True)
class QuarantineBatch:
    """一個隔離批次（``<root>/quarantine/<table>/<run_id>.parquet``）。"""

    table: str
    run_id: str
    path: Path
    rows: int
