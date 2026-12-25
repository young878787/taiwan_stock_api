"""由行情正本（PostgreSQL）查詢：單一標的全部歷史、跨標的分頁。

`market_snapshot` 內的每一次讀取與資料版本屬於同一個時點，不會讀到寫入一半的內容。
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Any

import polars as pl
from psycopg import sql

from kstock.config.settings import Settings
from kstock.db import open_database
from kstock.db.pool import Connection
from kstock.storage.market import read_release
from kstock.storage.market_sql import read_rows

OPERATORS = {"gte": ">=", "lte": "<=", "gt": ">", "lt": "<", "eq": "="}


@dataclass(frozen=True)
class Condition:
    column: str
    operator: str  # OPERATORS 的鍵
    value: float


@dataclass(frozen=True)
class PageQuery:
    """跨標的查詢。排序值相同時依（代碼, 日期）；空值一律排最後。"""

    table: str
    columns: tuple[str, ...]
    sort: str
    limit: int
    symbols: Sequence[str] | None = None
    start: date | None = None
    end: date | None = None
    market: str | None = None
    conditions: Sequence[Condition] = ()
    descending: bool = False
    after: tuple[Any, str, date] | None = None  # 上一頁最後一列的（排序值, 代碼, 日期）


class MarketSnapshot:
    def __init__(self, conn: Connection) -> None:
        self._conn = conn
        self.data_version = read_release(conn)

    def symbol(self, table: str, symbol: str, columns: Sequence[str] | None = None) -> pl.DataFrame:
        """該標的全部日期，依日期升冪；查無時回空表。"""
        order = sql.SQL("ORDER BY {}").format(sql.Identifier("ex_date" if table == "adj_event" else "date"))
        where = sql.SQL("symbol = %(symbol)s")
        return read_rows(self._conn, table, where, {"symbol": symbol}, tail=order, columns=columns)

    def exists(self, symbol: str) -> bool:
        """有沒有日K：是否為已知標的的判準。"""
        found = self._conn.execute("SELECT 1 FROM market.daily WHERE symbol = %s LIMIT 1", (symbol,))
        return found.fetchone() is not None

    def page(self, query: PageQuery) -> pl.DataFrame:
        """最多 `limit` 列；要知道有沒有下一頁，呼叫端多要一列。"""
        parts: list[sql.Composable] = [sql.SQL("true")]
        params: dict[str, Any] = {"limit": query.limit}

        def add(text: str, column: str, value: Any) -> None:
            name = f"p{len(params)}"
            params[name] = value
            parts.append(sql.SQL(text).format(sql.Identifier(column), sql.Placeholder(name)))

        if query.symbols is not None:
            add("{} = ANY({})", "symbol", list(query.symbols))
        if query.start is not None:
            add("{} >= {}", "date", query.start)
        if query.end is not None:
            add("{} <= {}", "date", query.end)
        if query.market is not None:
            add("{} = {}", "market", query.market)
        for condition in query.conditions:
            add(f"{{}} {OPERATORS[condition.operator]} {{}}", condition.column, condition.value)
        if query.after is not None:
            value, params["after_symbol"], params["after_date"] = query.after
            parts.append(_after(query, value, params))
        tail = sql.SQL("ORDER BY {} {} NULLS LAST, symbol, date LIMIT %(limit)s").format(
            sql.Identifier(query.sort), sql.SQL("DESC" if query.descending else "ASC")
        )
        return read_rows(self._conn, query.table, sql.SQL(" AND ").join(parts), params, tail=tail, columns=query.columns)


def _after(query: PageQuery, value: Any, params: dict[str, Any]) -> sql.Composable:
    """排在上一頁最後一列之後的條件。"""
    later = sql.SQL("(symbol, date) > (%(after_symbol)s, %(after_date)s)")
    if query.sort == "symbol" and not query.descending:
        return later  # 與排序完全相同，走得到主鍵索引
    column = sql.Identifier(query.sort)
    if value is None:
        return sql.SQL("({} IS NULL AND {})").format(column, later)
    params["after_value"] = value
    return sql.SQL("({0} {1} %(after_value)s OR ({0} = %(after_value)s AND {2}) OR {0} IS NULL)").format(
        column, sql.SQL("<" if query.descending else ">"), later
    )


@contextmanager
def market_snapshot(settings: Settings) -> Iterator[MarketSnapshot]:
    with open_database(settings).transaction(snapshot=True) as conn:
        yield MarketSnapshot(conn)


def market_release(settings: Settings) -> str | None:
    """目前的資料版本；daily 沒有資料時為 None。"""
    with open_database(settings).connection() as conn:
        return read_release(conn)
