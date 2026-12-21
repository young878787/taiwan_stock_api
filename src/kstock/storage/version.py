"""資料版本：正本最後資料日 + 正本檔案雜湊前 8 碼（契約 ``common.schema.json#/$defs/data_version``）。"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import polars as pl

# 路徑 → (stat 指紋, sha256)。指紋含 inode 與 ctime（使用者無法回填），
# 原子替換或原地改寫都會換指紋；快取只省重算，結果只取決於檔案內容。
_CACHE: dict[Path, tuple[tuple[int, int, int, int], str]] = {}


def file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        stat = os.fstat(handle.fileno())
        fingerprint = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        cached = _CACHE.get(path)
        if cached and cached[0] == fingerprint:
            return cached[1]
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    _CACHE[path] = (fingerprint, digest)
    return digest


def data_version(normalized_dir: Path) -> str | None:
    """例 ``2026-12-18+3f2a9c1d``；daily 表沒有資料時回 None。

    日期取 daily 的最後一天（calendar 會含未來日期，不能用）；
    雜湊涵蓋 ``normalized/`` 下全部 parquet 的相對路徑與內容。
    """
    daily = sorted(normalized_dir.glob("daily/year=*/*.parquet"))
    if not daily:
        return None
    last_year = daily[-1].parent
    last_date = pl.read_parquet(
        [p for p in daily if p.parent == last_year], columns=["date"], hive_partitioning=False
    )["date"].max()
    if last_date is None:
        return None
    combined = hashlib.sha256()
    for path in sorted(normalized_dir.rglob("*.parquet"), key=lambda p: p.relative_to(normalized_dir).as_posix()):
        combined.update(f"{path.relative_to(normalized_dir).as_posix()}\0{file_sha256(path)}\n".encode())
    return f"{last_date.isoformat()}+{combined.hexdigest()[:8]}"
