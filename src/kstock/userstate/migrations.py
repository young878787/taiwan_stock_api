"""app.sqlite3 的結構遷移（PRAGMA user_version）。

新增版本：寫一個 `_vN(conn)` 並接在 `MIGRATIONS` 尾端；已發布的遷移不得修改。
每一步在獨立交易內執行，失敗即整步回滾。遷移函式內不得呼叫 `commit`／`executescript`。
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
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


def _v2(conn: sqlite3.Connection) -> None:
    """線條由「每檔整組一列」改為「一條線一列」（2026-12-22）；舊表 `drawings` 保留原樣、不再寫。"""
    conn.execute("""
        CREATE TABLE drawing_items (
            seq INTEGER PRIMARY KEY,
            symbol TEXT NOT NULL,
            id TEXT NOT NULL COLLATE NOCASE,
            body TEXT NOT NULL,
            rev INTEGER NOT NULL,
            last_op_id TEXT COLLATE NOCASE,
            deleted_at TEXT,
            updated_at TEXT NOT NULL,
            UNIQUE (symbol, id)
        )
    """)
    conn.execute("CREATE INDEX drawing_items_by_rev ON drawing_items (symbol, rev)")
    conn.execute("""
        CREATE TABLE drawing_revisions (
            symbol TEXT PRIMARY KEY,
            rev INTEGER NOT NULL,
            purged_rev INTEGER NOT NULL DEFAULT 0
        )
    """)
    for symbol, body in [tuple(row) for row in conn.execute("SELECT symbol, body FROM drawings ORDER BY symbol")]:
        items = json.loads(body)["items"]
        seen: set[str] = set()
        for rev, item in enumerate(items, start=1):
            if item["id"].lower() in seen:  # v1 契約沒擋同組 id 重複：換新 id，不丟線
                item["id"] = str(uuid.uuid4())
            seen.add(item["id"].lower())
            conn.execute(
                "INSERT INTO drawing_items (symbol, id, body, rev, updated_at) VALUES (?, ?, ?, ?, ?)",
                (symbol, item["id"], json.dumps(item, ensure_ascii=False), rev, item.get("updated_at") or item["created_at"]),
            )
        if items:
            conn.execute("INSERT INTO drawing_revisions (symbol, rev) VALUES (?, ?)", (symbol, len(items)))


MIGRATIONS: tuple[Migration, ...] = (_v1, _v2)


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
