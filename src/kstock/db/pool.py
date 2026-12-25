"""連線池與交易。

- 每個程序對同一個資料庫只有一個池（`open_database`），上限 `MAX_CONNECTIONS` 條，用到才連。
- 逾時：連線（含等空閒連線）5 秒、等鎖 5 秒、一般查詢 10 秒；大量載入與核對用 `transaction(timeout_s=…)` 放寬。
- 連線中斷換成 `DatabaseUnavailable`（`ConnectionError`）、超過上述時限換成 `DatabaseBusy`（`TimeoutError`），
  兩者的錯誤分類都是 network；其餘 SQL 錯誤原樣拋出。
- 連線是 autocommit：單句直接 `connection()`，多句要一起生效用 `transaction()`。
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import errors
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolClosed, PoolTimeout

from kstock.config.settings import Settings
from kstock.db.migrate import migrate

MAX_CONNECTIONS = 8
CONNECT_TIMEOUT_S = 5
LOCK_TIMEOUT_S = 5
STATEMENT_TIMEOUT_S = 10

Connection = psycopg.Connection[dict[str, Any]]

# 伺服器關閉、重啟中、連線數滿：對呼叫端都是「現在連不上，稍後會好」
_GONE = (errors.AdminShutdown, errors.CrashShutdown, errors.CannotConnectNow, errors.TooManyConnections)
_TIMEOUTS = (errors.QueryCanceled, errors.LockNotAvailable)
_KEYS = {
    "db_host": "KSTOCK_DB_HOST",
    "db_port": "KSTOCK_DB_PORT",
    "db_name": "KSTOCK_DB_NAME",
    "db_user": "KSTOCK_DB_USER",
    "db_password": "KSTOCK_DB_PASSWORD",
}


class DatabaseNotConfigured(RuntimeError):
    """`.env` 缺少資料庫設定；訊息只列缺哪個鍵。"""


class DatabaseUnavailable(ConnectionError):
    """連不上，或連線中途斷掉。"""


class DatabaseBusy(TimeoutError):
    """等鎖或查詢超過時限；連線還在，重試或縮小範圍就可能成功。"""


def _conninfo(settings: Settings) -> str:
    if missing := [key for name, key in _KEYS.items() if not getattr(settings, name)]:
        raise DatabaseNotConfigured(f"缺少資料庫設定 {'、'.join(missing)}：請填在專案根目錄的 .env")
    options = {
        "timezone": "Asia/Taipei",
        "lock_timeout": f"{LOCK_TIMEOUT_S}s",
        "statement_timeout": f"{STATEMENT_TIMEOUT_S}s",
        # 交易開著卻沒人用（程序卡住）時自動中斷，不讓它一直占著鎖
        "idle_in_transaction_session_timeout": "300s",
    }
    return make_conninfo(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password,
        connect_timeout=CONNECT_TIMEOUT_S,
        application_name="kstock",
        options=" ".join(f"-c {name}={value}" for name, value in options.items()),
    )


class Database:
    """一個資料庫的連線池。可跨執行緒共用；借出的連線不可。"""

    def __init__(self, settings: Settings, *, max_size: int = MAX_CONNECTIONS) -> None:
        self._conninfo = _conninfo(settings)
        self.label = f"{settings.db_host}:{settings.db_port}/{settings.db_name}"
        self._down = False
        self._pool = ConnectionPool(
            self._conninfo,
            min_size=0,
            max_size=max_size,
            timeout=CONNECT_TIMEOUT_S,
            reconnect_timeout=CONNECT_TIMEOUT_S,
            kwargs={"autocommit": True, "row_factory": dict_row},
            check=ConnectionPool.check_connection,  # 資料庫重啟後，池裡的舊連線在借出前就換掉
            open=True,
        )

    def __repr__(self) -> str:
        return f"Database({self.label})"

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        """借一條 autocommit 連線；離開即歸還。"""
        try:
            self._probe()
            with self._pool.connection() as conn:
                try:
                    yield conn
                except _TIMEOUTS as exc:
                    raise DatabaseBusy(f"資料庫逾時：{exc.diag.message_primary}") from exc
                except psycopg.OperationalError as exc:
                    if conn.closed or conn.broken or isinstance(exc, _GONE):
                        raise self._unavailable() from exc
                    raise
        except (PoolTimeout, PoolClosed) as exc:
            self._down = True
            raise self._unavailable() from exc

    @contextmanager
    def transaction(self, *, snapshot: bool = False, timeout_s: float | None = None) -> Iterator[Connection]:
        """離開時提交，有例外則全部回滾。

        `snapshot`：唯讀且整段看到同一個時點（REPEATABLE READ）。`timeout_s`：這個交易內每句的上限。
        """
        with self.connection() as conn, conn.transaction():
            if snapshot:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            if timeout_s is not None:
                conn.execute("SELECT set_config('statement_timeout', %s, true)", (f"{int(timeout_s * 1000)}ms",))
            yield conn

    def _probe(self) -> None:
        """上次連不上時先試一次直連：還沒恢復就立刻失敗，不讓每個請求都等滿逾時。"""
        if not self._down:
            return
        try:
            psycopg.connect(self._conninfo).close()
        except psycopg.OperationalError as exc:
            raise self._unavailable() from exc
        self._down = False

    def _unavailable(self) -> DatabaseUnavailable:
        return DatabaseUnavailable(f"資料庫連不上（{self.label}）")


_databases: dict[str, Database] = {}
_lock = threading.Lock()


def open_database(settings: Settings) -> Database:
    """本程序共用的連線池；第一次開啟時把結構升到最新。"""
    key = _conninfo(settings)
    with _lock:
        if (existing := _databases.get(key)) is not None:
            return existing
        database = Database(settings)
        try:
            migrate(database)
        except BaseException:
            database.close()
            raise
        _databases[key] = database
        return database


def close_all() -> None:
    """關閉本程序的所有連線池（停機與測試用）；之後 `open_database` 會重新建立。"""
    with _lock:
        databases = list(_databases.values())
        _databases.clear()
    for database in databases:
        database.close()
