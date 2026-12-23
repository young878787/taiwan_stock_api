"""`<run_dir>/ops.sqlite3` 的共用存取（alert 由 obs、job_run 由 daemon）。

多個元件共用一個檔，版本記在 `schema_version(component, version)`，各自獨立遷移
（`PRAGMA user_version` 只有一個值，放不下）。
"""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

OPS_DB_NAME = "ops.sqlite3"


class OpsDbMissing(FileNotFoundError):
    """唯讀開啟時檔案還不存在（collector 尚未寫過）。"""


def default_path(settings) -> Path:
    return settings.run_dir / OPS_DB_NAME


def connect(path: str | Path, readonly: bool = False, *, timeout: float = 5.0) -> sqlite3.Connection:
    """回傳 autocommit 連線（列為 `sqlite3.Row`）；多句要一起生效時用 `transaction()`。

    可寫：建父目錄、開 WAL。唯讀：檔案不存在時 raise `OpsDbMissing`，不建立任何東西。
    `timeout` 即 busy_timeout（秒）。連線不可跨執行緒共用，每個執行緒自己開。
    """
    path = Path(path)
    if readonly:
        if not path.is_file():
            raise OpsDbMissing(f"找不到 {path}")
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=timeout, isolation_level=None)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=timeout, isolation_level=None)
        _enable_wal(conn, timeout)
    conn.row_factory = sqlite3.Row
    return conn


def _enable_wal(conn: sqlite3.Connection, timeout: float) -> None:
    # 多個連線同時首次切換 WAL 時 SQLite 可能不經 busy handler 直接回報鎖定，這裡自行重試
    deadline = time.monotonic() + timeout
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() > deadline:
                conn.close()
                raise
            time.sleep(0.02)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """`BEGIN IMMEDIATE`：一開始就取寫入鎖，讀後寫不會被別人插入。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _statements(script: str) -> Iterator[str]:
    """逐句切開（`executescript` 會自行 commit，無法與版本號放在同一交易）。"""
    buffer = ""
    for piece in script.split(";"):
        buffer += piece + ";"
        if sqlite3.complete_statement(buffer):
            if buffer.strip(" \n\t;"):
                yield buffer
            buffer = ""
    if buffer.strip(" \n\t;"):
        yield buffer.removesuffix(";")


def migrate(conn: sqlite3.Connection, component: str, migrations: list[str]) -> int:
    """把 `component` 的 schema 升到 `len(migrations)`，回傳該版本。

    `migrations[i]` 是由版本 i 升到 i+1 的 SQL（可多句）；已發布的項目不得修改，只能往後加。
    待套用的版本在同一交易內完成，任一失敗全部回滾。資料庫版本比程式新時 raise。
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]*", component):
        raise ValueError(f"元件名稱只能用小寫英數與底線：{component!r}")
    with transaction(conn):
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version(component TEXT PRIMARY KEY, version INTEGER NOT NULL)"
        )
        row = conn.execute("SELECT version FROM schema_version WHERE component = ?", (component,)).fetchone()
        current = row[0] if row else 0
        if current > len(migrations):
            raise RuntimeError(f"{component} 的資料庫版本 {current} 比程式（{len(migrations)}）新")
        for script in migrations[current:]:
            for statement in _statements(script):
                conn.execute(statement)
        conn.execute(
            "INSERT INTO schema_version(component, version) VALUES (?, ?) "
            "ON CONFLICT(component) DO UPDATE SET version = excluded.version",
            (component, len(migrations)),
        )
    return len(migrations)
