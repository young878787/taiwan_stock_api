"""API 的組裝層資料來源：採集端現況（daemon／ops）與前復權（serving）。

系統端點只依賴 `SystemSource` 介面，`create_app` 可注入替身；預設是唯讀讀取本機檔案的 `CollectorSource`。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol

import polars as pl

from kstock.config.settings import Settings
from kstock.daemon import runstore
from kstock.daemon.status import build_snapshot
from kstock.obs import now_taipei
from kstock.obs.health import HealthSnapshot
from kstock.ops.logquery import query_logs
from kstock.serving.adjust import adjust_bars

ForwardAdjuster = Callable[[pl.DataFrame, pl.DataFrame], pl.DataFrame]
"""(單一標的日K, 該標的的 adj_event) → 列數與順序不變、開高低收已前復權的日K。"""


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
        job: str | None,
        category: str | None,
        level: str | None,
        since: date | datetime | None,
        limit: int,
    ) -> tuple[list[dict], bool]:
        """（事件由舊到新, 是否因超過 `limit` 截斷）；`level` 是最低等級。"""


class CollectorSource:
    """讀 `ops.sqlite3`、正本與日誌檔；採集服務沒在跑、檔案還不存在時也要能回答。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def snapshot(self) -> HealthSnapshot:
        return build_snapshot(self._settings, now_taipei())

    def job_runs(self, **filters) -> list[dict]:
        return runstore.list_runs(self._settings, **filters)

    def log_events(self, **filters) -> tuple[list[dict], bool]:
        return query_logs(self._settings.log_dir, **filters)


def forward_adjust(bars: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """只計入 `ex_date` 不晚於最後一根 K 棒的事件：已公告但還沒到的除權息不得讓歷史價格提前打折。"""
    return adjust_bars(bars, events.filter(pl.col("ex_date") <= bars["date"].max()), "forward")
