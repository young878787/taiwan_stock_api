"""結構遷移：依編號套用 `migrations/NNNN_*.sql`。

已發布的檔案不得修改，只能往後加。待套用的全部在同一個交易內完成，任一失敗就全部回滾；
多個程序同時啟動時以交易層級的 advisory lock 排隊，每個版本只套用一次。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kstock.db.pool import Database

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_FILE = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")
_LOCK_KEY = 0x6B73746F  # 「ksto」；只用來讓遷移彼此排隊
_WAIT_S = 60.0


class SchemaTooNew(RuntimeError):
    """資料庫的結構比程式新：這份程式是舊的，不得繼續寫入。"""


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    """依編號排序；編號必須從 0001 起連續。"""
    files = sorted(directory.glob("*.sql"))
    for number, path in enumerate(files, 1):
        match = _FILE.fullmatch(path.name)
        if match is None or int(match[1]) != number:
            raise ValueError(f"遷移檔編號不連續或檔名不合規：{path.name}（應為 {number:04d}_*.sql）")
    return files


def migrate(database: Database, directory: Path = MIGRATIONS_DIR) -> int:
    """升到最新版並回傳版本號；已是最新時不做任何事。"""
    files = migration_files(directory)
    with database.transaction(timeout_s=_WAIT_S) as conn:
        conn.execute("SELECT set_config('lock_timeout', %s, true)", (f"{int(_WAIT_S)}s",))
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS public.schema_version("
            "version integer PRIMARY KEY, name text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        current = conn.execute("SELECT coalesce(max(version), 0) AS version FROM public.schema_version").fetchone()
        version = current["version"] if current else 0
        if version > len(files):
            raise SchemaTooNew(f"資料庫結構版本 {version} 比程式（{len(files)}）新：請更新程式")
        for number, path in enumerate(files[version:], version + 1):
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO public.schema_version(version, name) VALUES (%s, %s)", (number, path.stem))
    return len(files)
