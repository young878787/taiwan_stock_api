"""日誌保留期與磁碟空間（D12）；由 `maintenance` 工作呼叫。

- 超過 7 天的 `.jsonl` 壓成 `.gz`；超過分類保留期的刪除。日期以檔名為準。
- `audit`、`alert` 永久保留（只壓縮）。
- `payloads/` 現場檔保留 90 天（依檔案修改時間），清空的 run 資料夾一併移除。
- 不認得的檔案與資料夾不動。
"""

from __future__ import annotations

import gzip
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from kstock.obs.clock import now_taipei

RETENTION_DAYS: dict[str, int | None] = {
    "scheduler": 90,
    "ingest": 90,
    "quality": 365,
    "serving": 30,
    "api": 30,
    "backtest": 90,
    "shioaji": 30,
    "audit": None,
    "alert": None,
}
PAYLOAD_RETENTION_DAYS = 90
COMPRESS_AFTER_DAYS = 7


@dataclass
class RetentionResult:
    compressed: list[Path] = field(default_factory=list)
    deleted: list[Path] = field(default_factory=list)


def _compress(path: Path) -> Path:
    """壓縮成 `<檔名>.gz`；已有壓縮檔（壓縮後又補寫）就串接成多段 gzip，不覆蓋舊內容。"""
    target = path.with_name(path.name + ".gz")
    temp = target.with_name(target.name + ".tmp")
    with temp.open("wb") as out:
        if target.exists():
            with target.open("rb") as previous:
                shutil.copyfileobj(previous, out)
        with path.open("rb") as source, gzip.GzipFile(filename=path.name, fileobj=out, mode="wb") as packed:
            shutil.copyfileobj(source, packed)
    os.replace(temp, target)
    path.unlink()
    return target


def _file_day(name: str, category: str) -> date | None:
    match = re.fullmatch(rf"{category}-(\d{{4}}-\d{{2}}-\d{{2}})\.jsonl(\.gz)?", name)
    try:
        return date.fromisoformat(match.group(1)) if match else None
    except ValueError:
        return None


def run_retention(log_dir: str | Path, *, now: datetime | None = None) -> RetentionResult:
    """套用保留期。`log_dir` 不存在時什麼都不做。"""
    log_dir = Path(log_dir)
    now = now_taipei() if now is None else now_taipei(lambda: now)
    today = now.date()
    result = RetentionResult()
    for category, keep in RETENTION_DAYS.items():
        for path in sorted((log_dir / category).glob("*")):
            day = _file_day(path.name, category)
            if day is None:
                continue
            age = (today - day).days
            if keep is not None and age > keep:
                path.unlink()
                result.deleted.append(path)
            elif age > COMPRESS_AFTER_DAYS and path.suffix == ".jsonl":
                result.compressed.append(_compress(path))

    payloads = log_dir / "payloads"
    cutoff = (now - timedelta(days=PAYLOAD_RETENTION_DAYS)).timestamp()
    # 由深到淺，子資料夾清空後父資料夾才刪得掉
    for path in sorted(payloads.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_file() and path.stat().st_mtime < cutoff:
            path.unlink()
            result.deleted.append(path)
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return result


def disk_free_gb(path: str | Path) -> float:
    """`path` 所在磁碟的可用空間（GiB）；路徑尚未建立時看最近的既有上層。"""
    path = Path(path).resolve()
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free / 1024**3
