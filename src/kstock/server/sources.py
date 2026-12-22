"""組裝時注入的資料來源接點。

系統端點（status／jobs／logs）的資料在常駐採集服務與 `kstock.ops`，前復權在 `kstock.serving`；
這裡只定義介面，`create_app` 未注入時一律回 503，不在本套件另寫一份實作。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol

import polars as pl

from kstock.obs.health import HealthSnapshot

ForwardAdjuster = Callable[[pl.DataFrame, pl.DataFrame], pl.DataFrame]
"""(單一標的日K, 該標的的 adj_event) → 列數與順序不變、開高低收已前復權的日K。"""


class NotWired(RuntimeError):
    """功能尚未接上資料來源（API 回 503）。"""


class SystemSource(Protocol):
    def snapshot(self) -> HealthSnapshot:
        """燈號判定要的快照。"""

    def job_runs(
        self, *, since: date | datetime | None, state: str | None, job: str | None, limit: int
    ) -> list[dict]:
        """新到舊；欄位即 `contracts/api/job_runs.schema.json` 的項目。"""

    def log_events(
        self,
        *,
        run_id: str | None,
        category: str | None,
        level: str | None,
        since: date | datetime | None,
        limit: int,
    ) -> tuple[list[dict], bool]:
        """（事件由舊到新, 是否因超過 `limit` 截斷）；`level` 是最低等級。"""


class UnwiredSystemSource:
    """預設值：常駐採集服務的查詢函式尚未接上。"""

    def _unwired(self):
        raise NotWired("系統狀態資料來源尚未接線")

    def snapshot(self) -> HealthSnapshot:
        self._unwired()

    def job_runs(self, **filters) -> list[dict]:
        self._unwired()

    def log_events(self, **filters) -> tuple[list[dict], bool]:
        self._unwired()


def unwired_adjuster(bars: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    raise NotWired("前復權（adjust=forward）尚未接線")
