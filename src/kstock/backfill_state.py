"""回補的持久狀態：checkpoint（`ops.backfill_unit`、`ops.backfill_meta`）與執行前的行情備份。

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
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from kstock.config.settings import Settings
from kstock.db import Database, open_database
from kstock.db.backup import SCHEMAS, dump

FINISHED = ("done", "holiday")
_DISK_MARGIN = 2 * 1024**3  # 回補後正本約增至數百 MB，另留暫存檔空間
_SUMS = "SHA256SUMS"
_DUMP = "market.dump"

Key = tuple[str, str, str]  # (table, market, period)


@dataclass(frozen=True)
class Row:
    status: str
    rows: int = 0
    message: str = ""
    quarantine: str = ""


class Checkpoint:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def _database(self) -> Database:
        return open_database(self._settings)

    def all(self) -> dict[Key, Row]:
        with self._database.connection() as conn:
            rows = conn.execute("SELECT * FROM ops.backfill_unit").fetchall()
        return {
            (r["table_name"], r["market"], r["period"]): Row(r["status"], r["rows"], r["message"], r["quarantine"])
            for r in rows
        }

    def set_many(self, entries: Iterable[tuple[Key, Row]], now: datetime) -> None:
        values = [(*key, r.status, r.rows, r.message, r.quarantine, now) for key, r in entries]
        with self._database.transaction() as conn, conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO ops.backfill_unit VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (table_name, market, period) DO UPDATE SET status = excluded.status, rows = excluded.rows, "
                "message = excluded.message, quarantine = excluded.quarantine, updated_at = excluded.updated_at",
                values,
            )

    def forget(self, keys: Iterable[Key]) -> None:
        with self._database.transaction() as conn, conn.cursor() as cursor:
            cursor.executemany(
                "DELETE FROM ops.backfill_unit WHERE table_name = %s AND market = %s AND period = %s", list(keys)
            )

    def meta(self, key: str) -> str | None:
        with self._database.connection() as conn:
            row = conn.execute("SELECT value FROM ops.backfill_meta WHERE key = %s", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._database.connection() as conn:
            conn.execute(
                "INSERT INTO ops.backfill_meta VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


# ---------------------------------------------------------------- 備份


class BackupError(RuntimeError):
    """無法安全備份正本（磁碟不足、複製結果不符、資料庫匯出失敗）。"""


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
    recorded = Checkpoint(settings).meta("backup")
    if recorded and Path(recorded).is_dir():
        return Path(recorded)
    found = sorted((Path(settings.data_dir) / "backups").glob(f"normalized-*/{_SUMS}"))
    return found[0].parent if found else None


def ensure_backup(settings: Settings, now: datetime) -> Path | None:
    """第一次寫入前備份行情；回傳基準備份的路徑（正本是空的 → None）。

    內含 `normalized/` 的複本（覆蓋率報告比對用）與資料庫的 `market.dump`（還原用，步驟見 docs/guides/backfill.md）。

    已記錄的基準備份仍與自己的 SHA256SUMS 相符就沿用（續跑不重做：要保留的是回補前的狀態）。
    備份檔可用 `cd <備份> && sha256sum -c SHA256SUMS` 驗證。
    """
    checkpoint = Checkpoint(settings)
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
    try:
        dump(settings, staging / _DUMP, SCHEMAS["market"])
    except RuntimeError as exc:
        raise BackupError(str(exc)) from exc
    (staging / _SUMS).write_text("".join(f"{h}  {name}\n" for name, h in current.items()), encoding="utf-8")
    staging.rename(target)
    checkpoint.set_meta("backup", str(target))
    return target
