"""app.sqlite3 的結構遷移（PRAGMA user_version）。

新增版本：寫一個 `_vN(conn)` 並接在 `MIGRATIONS` 尾端；已發布的遷移不得修改。
每一步在獨立交易內執行，失敗即整步回滾。遷移函式內不得呼叫 `commit`／`executescript`。
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

Migration = Callable[[sqlite3.Connection], None]


class SchemaTooNewError(RuntimeError):
    """資料庫版本比程式新：拒絕開啟，避免舊程式寫壞新結構。"""


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """寫入交易（連線須為 isolation_level=None）；一開始就取得寫鎖，讀後改不會被插隊。"""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.rollback()
        raise


def _v1(conn: sqlite3.Connection) -> None:
    for table in ("watchlists", "layouts"):
        conn.execute(f"""
            CREATE TABLE {table} (
                seq INTEGER PRIMARY KEY,
                id TEXT NOT NULL UNIQUE COLLATE NOCASE,
                body TEXT NOT NULL
            )
        """)
    conn.execute("CREATE TABLE drawings (symbol TEXT PRIMARY KEY, body TEXT NOT NULL)")
    conn.execute("""
        CREATE TABLE backtest_runs (
            seq INTEGER PRIMARY KEY,
            job_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
            state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'done', 'failed')),
            spec TEXT NOT NULL,
            spec_hash TEXT NOT NULL,
            data_version TEXT,
            request_id TEXT,
            submitted_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            result TEXT,
            error TEXT
        )
    """)


MIGRATIONS: tuple[Migration, ...] = (_v1,)


def enable_wal(conn: sqlite3.Connection, timeout: float) -> None:
    """切換 WAL（寫在資料庫檔內，一次即可）。

    多個連線同時首次開啟時，切換模式可能不經 busy_timeout 直接回報 locked，故自行重試。
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def migrate(conn: sqlite3.Connection, migrations: Sequence[Migration] = MIGRATIONS) -> None:
    def current() -> int:
        return conn.execute("PRAGMA user_version").fetchone()[0]

    while current() != len(migrations):  # 已是最新版時不搶寫鎖
        with transaction(conn):
            version = current()  # 取得寫鎖後重讀：可能已被別的連線升級
            if version > len(migrations):
                raise SchemaTooNewError(f"資料庫版本 {version} 比程式支援的 {len(migrations)} 新")
            if version < len(migrations):
                migrations[version](conn)
                conn.execute(f"PRAGMA user_version = {version + 1}")
