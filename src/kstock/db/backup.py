"""以 `pg_dump` 備份資料庫：使用者與維運狀態每天一份、行情每週一份。

- 檔案：``<KSTOCK_BACKUP_DIR>/state-YYYYMMDD.dump`` 保留 7 份、``market-YYYYMMDD.dump`` 保留 4 份；
  custom 格式（已壓縮），還原用 `pg_restore`，步驟見 docs/guides/operations.md。
- 先寫暫存檔，成功才換名、才刪舊檔：備份失敗時舊的都還在。
- 內容含密碼雜湊與登入紀錄，檔案只有擁有者可讀。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from kstock.config.settings import Settings
from kstock.db.pool import open_database

KEEP = {"state": 7, "market": 4}
# schema_version 在 public：還原後程式才知道結構版本
SCHEMAS = {"state": ("public", "app", "ops"), "market": ("market",)}
MARKET_INTERVAL = timedelta(days=7)
TIMEOUT_S = 420  # 兩份都逾時仍在工作的 15 分鐘之內


@dataclass(frozen=True)
class BackupResult:
    created: tuple[Path, ...]
    removed: tuple[Path, ...]

    @property
    def size(self) -> int:
        return sum(path.stat().st_size for path in self.created)


def pg_program(name: str) -> str:
    """PostgreSQL 用戶端程式的位置：PATH 優先，其次 Debian／Ubuntu 的安裝路徑（取最新版）。"""
    if found := shutil.which(name):
        return found
    if candidates := sorted(Path("/usr/lib/postgresql").glob(f"*/bin/{name}"), key=lambda p: int(p.parts[4])):
        return str(candidates[-1])
    raise FileNotFoundError(f"找不到 {name}：請安裝 PostgreSQL 用戶端套件")


def backups(directory: Path, kind: str) -> list[Path]:
    """舊到新。"""
    return sorted(directory.glob(f"{kind}-[0-9]*.dump"))


def _day(path: Path) -> date:
    return date.fromisoformat(path.stem.rpartition("-")[2])


def run_backup(settings: Settings, today: date) -> BackupResult:
    """可重跑：同一天重做會換掉當天那一份。資料庫連不上時 raise `DatabaseUnavailable`。"""
    with open_database(settings).connection() as conn:
        conn.execute("SELECT 1")
    directory = Path(settings.backup_dir)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    existing = backups(directory, "market")
    due = not existing or today - _day(existing[-1]) >= MARKET_INTERVAL
    kinds = ("state", "market") if due else ("state",)
    created = tuple(dump(settings, directory / f"{kind}-{today:%Y%m%d}.dump", SCHEMAS[kind]) for kind in kinds)
    removed = tuple(path for kind in kinds for path in backups(directory, kind)[: -KEEP[kind]])
    for path in removed:
        path.unlink()
    return BackupResult(created, removed)


def dump(settings: Settings, target: Path, schemas: tuple[str, ...]) -> Path:
    """把指定的 schema 備份成一個檔案；失敗 raise `RuntimeError`，不留下半個檔案。"""
    temporary = target.with_name(f"{target.name}.tmp")
    command = [
        pg_program("pg_dump"), "--format=custom", "--no-owner", "--no-privileges", f"--file={temporary}",
        f"--host={settings.db_host}", f"--port={settings.db_port}", f"--username={settings.db_user}",
        "--no-password", *(f"--schema={name}" for name in schemas), settings.db_name,
    ]
    try:
        os.close(os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
        # 密碼走子程序的環境變數，不出現在指令列（同機其他使用者看得到指令列）
        done = subprocess.run(
            command, env={**os.environ, "PGPASSWORD": settings.db_password}, capture_output=True, text=True, timeout=TIMEOUT_S
        )
        if done.returncode != 0:
            raise RuntimeError(f"pg_dump 失敗（{done.returncode}）：{done.stderr.strip()[-500:]}")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
