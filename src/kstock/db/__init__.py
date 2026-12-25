"""PostgreSQL 存取的最底層：連線池、交易、結構遷移（ADR 0014）。

只依賴 psycopg 與 `kstock.config`（硬邊界 HB-24）；SQL 由各模組自己寫，連線一律由這裡取得。
"""

from kstock.db.migrate import SchemaTooNew, migrate
from kstock.db.pool import (
    MAX_CONNECTIONS,
    Database,
    DatabaseBusy,
    DatabaseNotConfigured,
    DatabaseUnavailable,
    close_all,
    open_database,
)

__all__ = [
    "MAX_CONNECTIONS",
    "Database",
    "DatabaseBusy",
    "DatabaseNotConfigured",
    "DatabaseUnavailable",
    "SchemaTooNew",
    "close_all",
    "migrate",
    "open_database",
]
