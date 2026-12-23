"""採集工作的共同介面：daemon 只認識這裡的型別（設計文件 D10）。

工作本體是 `JobFunction`：不自己排程、不自己拿鎖、可重跑（冪等），失敗一律 raise `kstock.obs` 的分類例外。
"""

from __future__ import annotations

import gzip
import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path

from kstock.adapters.official import OfficialClient, RawResponse
from kstock.config.settings import Settings
from kstock.obs import now_taipei
from kstock.storage.parquet import ParquetStore


@dataclass(frozen=True)
class JobContext:
    """一次執行所需的全部外部依賴；測試以假物件注入。"""

    trade_date: date
    run_id: str
    settings: Settings
    store: ParquetStore
    official: OfficialClient
    clock: Callable[[], datetime] = now_taipei
    sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class JobResult:
    """成功結果；`rows` 寫進 job_run，`detail` 進日誌。"""

    rows: int = 0
    changed_symbols: frozenset[str] = frozenset()  # 服務層只重建這些
    detail: Mapping[str, object] = field(default_factory=dict)


JobFunction = Callable[[JobContext], JobResult]


# ---------------------------------------------------------------- 價量暫值／最終值狀態


@dataclass(frozen=True)
class IngestState:
    """`<run_dir>/ingest_state.json`：只由持有 collector 鎖的程序寫入，服務層重建時唯讀。

    provisional_volume_date：成交量仍是暫值的交易日（必為 daily 最後日期），最終量入庫後為 None。
    final_through：最終成交量已入庫的最後交易日。`prices` 不得以暫值覆寫這一天（含）以前的資料。
    """

    provisional_volume_date: date | None = None
    final_through: date | None = None

    @staticmethod
    def path(settings: Settings) -> Path:
        return Path(settings.run_dir) / "ingest_state.json"

    @classmethod
    def load(cls, settings: Settings) -> IngestState:
        path = cls.path(settings)
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(**{k: date.fromisoformat(v) if v else None for k, v in raw.items()})

    def save(self, settings: Settings) -> None:
        path = self.path(settings)
        path.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "provisional_volume_date": self.provisional_volume_date and self.provisional_volume_date.isoformat(),
            "final_through": self.final_through and self.final_through.isoformat(),
        }
        tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
        tmp.write_text(json.dumps(body), encoding="utf-8")
        os.replace(tmp, path)

    def with_provisional(self, day: date) -> IngestState:
        """`prices` 寫入暫值之後。"""
        if self.final_through is not None and day <= self.final_through:
            raise ValueError(f"{day} 的最終量已入庫，不得改回暫值")
        return replace(self, provisional_volume_date=day)

    def with_final(self, day: date) -> IngestState:
        """`prices_final` 或補跑過去交易日寫入最終值之後。"""
        final = day if self.final_through is None else max(day, self.final_through)
        pending = self.provisional_volume_date
        return replace(self, final_through=final, provisional_volume_date=None if pending is None or pending <= day else pending)


# ---------------------------------------------------------------- 現場保存


def save_payload(settings: Settings, run_id: str, raw: RawResponse) -> Path:
    """原始回應存成 `<log_dir>/payloads/<run_id>/<source>-<endpoint>.json.gz`；同名時加序號，不覆蓋。"""
    folder = Path(settings.log_dir) / "payloads" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{raw.source}-{raw.endpoint}".replace("/", "_")
    target, n = folder / f"{stem}.json.gz", 2
    while target.exists():
        target, n = folder / f"{stem}-{n}.json.gz", n + 1
    target.write_bytes(gzip.compress(raw.body, mtime=0))
    return target
