"""`market` schema 的低階讀寫：DataFrame 與 PostgreSQL 之間以 CSV COPY 互轉，數值逐位元還原。

只有 `kstock.storage` 可以寫這些表（硬邊界 HB-02）；其他模組經 `MarketStore` 或 `read_rows`。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import polars as pl
from psycopg import sql

from kstock.db.pool import Connection
from kstock.models.schema import TABLE_DATE_COLUMN, TABLE_DTYPES, TABLE_KEYS

MARKET_TABLES = tuple(TABLE_KEYS)
# 正常資料不會出現的字串；空字串與空值因此分得開
_NULL = r"\N"
_COPY_CHUNK = 1 << 20


def _name(table: str) -> sql.Composed:
    if table not in TABLE_KEYS:
        raise KeyError(f"unknown table: {table}")
    return sql.SQL("market.{}").format(sql.Identifier(table))


def _columns(names: Sequence[str]) -> sql.Composed:
    return sql.SQL(", ").join(map(sql.Identifier, names))


def read_rows(
    conn: Connection,
    table: str,
    where: sql.Composable | None = None,
    params: Mapping[str, Any] | None = None,
    *,
    tail: sql.Composable | None = None,
    columns: Sequence[str] | None = None,
) -> pl.DataFrame:
    """符合條件的列，型別依 ``TABLE_DTYPES``；沒有指定 `tail`（ORDER BY／LIMIT）時順序不保證。"""
    dtypes = TABLE_DTYPES[table]
    names = list(columns or dtypes)
    # 文字一律加引號：否則空字串會寫成空欄位，讀回來變成空值
    texts = [n for n in names if dtypes[n] == pl.Utf8]
    quoted = sql.SQL(", FORCE_QUOTE ({})").format(_columns(texts)) if texts else sql.SQL("")
    query = sql.SQL("COPY (SELECT {} FROM {} WHERE {} {}) TO STDOUT (FORMAT csv, NULL {}{})").format(
        _columns(names), _name(table), where or sql.SQL("true"), tail or sql.SQL(""), sql.Literal(_NULL), quoted
    )
    with conn.cursor() as cursor, cursor.copy(query, params) as copy:
        body = b"".join(copy)
    # 布林與時間戳先以文字讀入再轉：PostgreSQL 寫的是 t/f 與空白分隔的時間
    raw = {n: pl.Utf8 if dtypes[n] == pl.Boolean or isinstance(dtypes[n], pl.Datetime) else dtypes[n] for n in names}
    if not body:
        return pl.DataFrame(schema={n: dtypes[n] for n in names})
    frame = pl.read_csv(body, has_header=False, schema=raw, null_values=_NULL)
    return frame.with_columns(
        (pl.col(n) == "t") if dtypes[n] == pl.Boolean else pl.col(n).str.to_datetime("%Y-%m-%d %H:%M:%S%.f", time_unit="us")
        for n in names
        if raw[n] != dtypes[n]
    )


def read_partition(conn: Connection, table: str, year: int) -> pl.DataFrame:
    """一個快取檔應有的完整內容：依鍵排序（`year` = 0 為無日期的參考表）。"""
    where, params = sql.SQL("true"), {}
    if (column := TABLE_DATE_COLUMN.get(table)) is not None:
        where = sql.SQL("{0} >= %(start)s AND {0} < %(end)s").format(sql.Identifier(column))
        params = {"start": date(year, 1, 1), "end": date(year + 1, 1, 1)}
    return read_rows(conn, table, where, params).sort(TABLE_KEYS[table]).rechunk()


def copy_rows(conn: Connection, target: sql.Composable, frame: pl.DataFrame) -> None:
    """把整個 DataFrame 載入 `target`（欄位以名稱對應）。"""
    body = memoryview(frame.write_csv(include_header=False, null_value=_NULL, quote_style="non_numeric").encode())
    statement = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv, NULL {})").format(
        target, _columns(frame.columns), sql.Literal(_NULL)
    )
    with conn.cursor() as cursor, cursor.copy(statement) as copy:
        for start in range(0, len(body), _COPY_CHUNK):
            copy.write(body[start : start + _COPY_CHUNK])


def upsert_rows(conn: Connection, table: str, frame: pl.DataFrame) -> None:
    """同鍵覆寫。來源優先序由呼叫端先算好，這裡不判斷。須在交易內呼叫。"""
    if frame.is_empty():
        return
    keys = TABLE_KEYS[table]
    values = [c for c in frame.columns if c not in keys]
    temporary = sql.Identifier(f"incoming_{table}")
    conn.execute(sql.SQL("CREATE TEMP TABLE {} (LIKE {}) ON COMMIT DROP").format(temporary, _name(table)))
    copy_rows(conn, temporary, frame)
    conn.execute(
        sql.SQL("INSERT INTO {} ({names}) SELECT {names} FROM {} ON CONFLICT ({}) DO UPDATE SET {}").format(
            _name(table),
            temporary,
            _columns(keys),
            sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(sql.Identifier(c)) for c in values),
            names=_columns(frame.columns),
        )
    )
    conn.execute(sql.SQL("DROP TABLE {}").format(temporary))  # 同一交易內可能再寫同一張表


def read_states(conn: Connection) -> dict[tuple[str, int], str]:
    rows = conn.execute("SELECT table_name, year, sha256 FROM market.partition_state").fetchall()
    return {(r["table_name"], r["year"]): r["sha256"] for r in rows}


def write_state(conn: Connection, table: str, year: int, sha256: str, rows: int) -> None:
    conn.execute(
        "INSERT INTO market.partition_state(table_name, year, sha256, rows) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (table_name, year) DO UPDATE SET sha256 = excluded.sha256, rows = excluded.rows, updated_at = now()",
        (table, year, sha256, rows),
    )
