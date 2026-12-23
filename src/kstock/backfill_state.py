"""回補的持久狀態：checkpoint（`<run_dir>/backfill.sqlite3`）與執行前的正本備份。

checkpoint 以（表, 市場, 期間）為單位；期間是交易日 `YYYY-MM-DD`、指數的月份 `YYYY-MM` 或
除權息的年度 `YYYY`。狀態：

- done：已寫入正本（一定先寫正本、後記 done）。
- holiday：官方查無資料且庫內不認為是交易日，不再請求。
- partial：期間還沒走完（本月指數、本年除權息），已寫入，下次重抓。
- failed／quarantined：下次重抓。
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from kstock.config.settings import Settings

FINISHED = ("done", "holiday")
_DISK_MARGIN = 2 * 1024**3  # 回補後正本約增至數百 MB，另留暫存檔空間
_SUMS = "SHA256SUMS"

Key = tuple[str, str, str]  # (table, market, period)


@dataclass(frozen=True)
class Row:
    status: str
    rows: int = 0
    message: str = ""
    quarantine: str = ""


def checkpoint_path(settings: Settings) -> Path:
    return Path(settings.run_dir) / "backfill.sqlite3"


class Checkpoint:
    """每次操作自開連線；檔案在第一次寫入時才建立（dry-run 與查詢不留下任何檔案）。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            with conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS unit (table_name TEXT, market TEXT, period TEXT, status TEXT NOT NULL, "
                    "rows INTEGER NOT NULL, message TEXT NOT NULL, quarantine TEXT NOT NULL, updated_at TEXT NOT NULL, "
                    "PRIMARY KEY (table_name, market, period))"
                )
                conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                yield conn
        finally:
            conn.close()

    def all(self) -> dict[Key, Row]:
        if not self.path.exists():
            return {}
        with self._connect() as conn:
            rows = conn.execute("SELECT table_name, market, period, status, rows, message, quarantine FROM unit")
            return {(t, m, p): Row(*rest) for t, m, p, *rest in rows}

    def set_many(self, entries: Iterable[tuple[Key, Row]], now: datetime) -> None:
        values = [(*key, r.status, r.rows, r.message, r.quarantine, now.isoformat()) for key, r in entries]
        with self._connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO unit VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values)

    def forget(self, keys: Iterable[Key]) -> None:
        keys = list(keys)
        if not keys or not self.path.exists():
            return
        with self._connect() as conn:
            conn.executemany("DELETE FROM unit WHERE table_name = ? AND market = ? AND period = ?", keys)

    def meta(self, key: str) -> str | None:
        if not self.path.exists():
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))


# ---------------------------------------------------------------- 備份


class BackupError(RuntimeError):
    """無法安全備份正本（磁碟不足、複製結果不符）。"""


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _hashes(root: Path) -> dict[str, str]:
    """`root/normalized` 下每個 parquet 的 sha256，鍵為相對 `root` 的路徑。"""
    return {p.relative_to(root).as_posix(): _sha256(p) for p in sorted((root / "normalized").rglob("*.parquet"))}


def _manifest(backup: Path) -> dict[str, str]:
    path = backup / _SUMS
    if not path.exists():
        return {}
    pairs = (line.split("  ", 1) for line in path.read_text(encoding="utf-8").splitlines() if line)
    return {name: digest for digest, name in pairs}


def latest_backup(settings: Settings) -> Path | None:
    """回補前的基準備份：checkpoint 記錄的那一份，沒有就取最早的一份。"""
    recorded = Checkpoint(checkpoint_path(settings)).meta("backup")
    if recorded and Path(recorded).is_dir():
        return Path(recorded)
    found = sorted((Path(settings.data_dir) / "backups").glob(f"normalized-*/{_SUMS}"))
    return found[0].parent if found else None


def ensure_backup(settings: Settings, now: datetime) -> Path | None:
    """第一次寫入前備份 `normalized/`；回傳基準備份的路徑（正本是空的 → None）。

    已記錄的基準備份仍與自己的 SHA256SUMS 相符就沿用（續跑不重做：要保留的是回補前的狀態）。
    備份檔可用 `cd <備份> && sha256sum -c SHA256SUMS` 驗證。
    """
    checkpoint = Checkpoint(checkpoint_path(settings))
    recorded = checkpoint.meta("backup")
    if recorded and (expected := _manifest(Path(recorded))) and _hashes(Path(recorded)) == expected:
        return Path(recorded)

    data_dir = Path(settings.data_dir)
    source = Path(settings.normalized_dir)
    files = sorted(source.rglob("*.parquet"))
    if not files:
        return None
    current = {f"normalized/{p.relative_to(source).as_posix()}": _sha256(p) for p in files}
    backups = data_dir / "backups"
    for existing in sorted(backups.glob("normalized-*")):
        if _manifest(existing) == current and _hashes(existing) == current:
            checkpoint.set_meta("backup", str(existing))
            return existing

    size = sum(p.stat().st_size for p in files)
    free = shutil.disk_usage(data_dir).free
    if free < size + _DISK_MARGIN:
        raise BackupError(
            f"磁碟可用 {free / 1e9:.1f} GB，備份需 {size / 1e9:.2f} GB 外加 {_DISK_MARGIN / 1e9:.1f} GB 餘裕，不執行"
        )
    target = backups / f"normalized-{now:%Y%m%d-%H%M%S}"
    staging = target.with_name(target.name + ".tmp")
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(source, staging / "normalized")
    if _hashes(staging) != current:
        raise BackupError(f"備份內容與正本不符：{staging}")
    (staging / _SUMS).write_text("".join(f"{h}  {name}\n" for name, h in current.items()), encoding="utf-8")
    staging.rename(target)
    checkpoint.set_meta("backup", str(target))
    return target
