"""資料版本：正本最後資料日 + 正本檔案雜湊前 8 碼（契約 ``common.schema.json#/$defs/data_version``）。"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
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
    digests = {p.relative_to(normalized_dir).as_posix(): file_sha256(p) for p in normalized_dir.rglob("*.parquet")}
    years = sorted(path.rpartition("/")[0] for path in digests if path.startswith("daily/year="))
    if not years:
        return None
    latest = sorted(path for path in digests if path.startswith(f"{years[-1]}/"))
    last_date = _last_date(tuple(normalized_dir / path for path in latest), tuple(digests[path] for path in latest))
    return None if last_date is None else combine_version(last_date, digests)


@lru_cache(maxsize=8)
def _last_date(paths: tuple[Path, ...], digests: tuple[str, ...]) -> date | None:
    """`digests` 只當快取鍵：內容換了才重讀。"""
    return pl.read_parquet(list(paths), columns=["date"], hive_partitioning=False)["date"].max()


def combine_version(last_date: date, digests: Mapping[str, str]) -> str:
    """`digests`：正本檔相對 ``normalized/`` 的路徑 → sha256。"""
    combined = hashlib.sha256()
    for path, digest in sorted(digests.items()):
        combined.update(f"{path}\0{digest}\n".encode())
    return f"{last_date.isoformat()}+{combined.hexdigest()[:8]}"
