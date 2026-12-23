"""線條逐條同步的規則與 SQL（設計文件 §6.1「線條逐條同步」）；交易與連線由 `UserStateStore` 負責。

每檔一個單調遞增的 `rev`；每次有效寫入加 1 並記在被改的線上，所以「線在 base_rev 之後被改過」
等價於 `row.rev > base_rev`。刪除是軟刪除，留 `TOMBSTONE_DAYS` 天供增量同步。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timedelta

from kstock.userstate.models import MAX_DRAWINGS, DrawingItem, DrawingOp, DrawingOpResult, DrawingSet

TOMBSTONE_DAYS = 30


class RevisionConflict(ValueError):
    """整組覆寫的 base_rev 不是目前版本。"""

    def __init__(self, base_rev: int, rev: int) -> None:
        super().__init__(f"線條已更新到第 {rev} 版，不能以第 {base_rev} 版為基礎整組覆寫")
        self.rev = rev


def dump(item: DrawingItem) -> str:
    return json.dumps(item.to_contract(), ensure_ascii=False, allow_nan=False)


def _load(body: str) -> DrawingItem:
    return DrawingItem.model_validate_json(body)


def _revisions(conn: sqlite3.Connection, symbol: str) -> tuple[int, int]:
    """（目前版本, 已清掉的刪除紀錄中最大的版本）。"""
    row = conn.execute("SELECT rev, purged_rev FROM drawing_revisions WHERE symbol=?", (symbol,)).fetchone()
    return (row["rev"], row["purged_rev"]) if row else (0, 0)


def _next_rev(conn: sqlite3.Connection, symbol: str) -> int:
    conn.execute(
        "INSERT INTO drawing_revisions (symbol, rev) VALUES (?, 1) ON CONFLICT(symbol) DO UPDATE SET rev=rev+1",
        (symbol,),
    )
    return _revisions(conn, symbol)[0]


def _row(conn: sqlite3.Connection, symbol: str, item_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM drawing_items WHERE symbol=? AND id=?", (symbol, item_id)).fetchone()


def read(conn: sqlite3.Connection, symbol: str, since_rev: int | None = None) -> DrawingSet:
    """全量或增量。增量不可靠時（刪除紀錄已清掉、前端版本比伺服器新）回全量。"""
    rev, purged = _revisions(conn, symbol)
    document = {"schema_version": 2, "symbol": symbol, "interval": "1d", "rev": rev}
    incremental = since_rev is not None and purged <= since_rev <= rev
    rows = conn.execute(
        "SELECT id, body, deleted_at FROM drawing_items WHERE symbol=? AND rev>? ORDER BY seq",
        (symbol, since_rev if incremental else 0),
    ).fetchall()
    items = [_load(row["body"]) for row in rows if row["deleted_at"] is None]
    if not incremental:
        return DrawingSet(**document, items=items)
    deleted = [row["id"] for row in rows if row["deleted_at"] is not None]
    return DrawingSet(**document, since_rev=since_rev, items=items, deleted=deleted)


def _write(conn: sqlite3.Connection, symbol: str, item: DrawingItem, op_id: str | None, now: str) -> int:
    rev = _next_rev(conn, symbol)
    conn.execute(
        "INSERT INTO drawing_items (symbol, id, body, rev, last_op_id, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(symbol, id) DO UPDATE SET body=excluded.body, rev=excluded.rev,"
        " last_op_id=excluded.last_op_id, updated_at=excluded.updated_at, deleted_at=NULL",
        (symbol, item.id, dump(item), rev, op_id, now),
    )
    return rev


def _remove(conn: sqlite3.Connection, symbol: str, item_id: str, op_id: str | None, now: str) -> int:
    rev = _next_rev(conn, symbol)
    conn.execute(
        "UPDATE drawing_items SET rev=?, last_op_id=?, deleted_at=?, updated_at=? WHERE symbol=? AND id=?",
        (rev, op_id, now, now, symbol, item_id),
    )
    return rev


def _apply_one(conn: sqlite3.Connection, symbol: str, op: DrawingOp, now: str) -> DrawingOpResult:
    item_id = op.target_id
    row = _row(conn, symbol, item_id)

    def result(status: str, rev: int, **extra) -> DrawingOpResult:
        return DrawingOpResult(op_id=op.op_id, id=item_id, status=status, rev=rev, **extra)

    if row is not None:
        if row["last_op_id"] == op.op_id:
            return result("duplicate", row["rev"])
        gone = row["deleted_at"] is not None
        if op.type == "delete" and gone:
            return result("applied", row["rev"])
        if row["rev"] > op.base_rev:
            return result("conflict", row["rev"], **({} if gone else {"item": _load(row["body"])}))
    if op.type == "put":
        return result("applied", _write(conn, symbol, op.item, op.op_id, now))
    return result("applied", _remove(conn, symbol, item_id, op.op_id, now) if row is not None else 0)


def apply(conn: sqlite3.Connection, symbol: str, ops: Sequence[DrawingOp], now: datetime) -> tuple[int, list[DrawingOpResult]]:
    """逐條套用；回傳目前版本與每條結果。違反批次規則時拋 ValueError（呼叫端整批回滾）。"""
    targets = [op.target_id.lower() for op in ops]
    if len(set(targets)) != len(targets):
        raise ValueError("同一批操作不得重複指定同一條線")
    _purge(conn, symbol, now)
    stamp = now.isoformat(timespec="seconds")
    results = [_apply_one(conn, symbol, op, stamp) for op in ops]
    _check_limit(conn, symbol)
    return _revisions(conn, symbol)[0], results


def replace(conn: sqlite3.Connection, symbol: str, items: Sequence[DrawingItem], base_rev: int, now: datetime) -> None:
    """整組取代：內容沒變的線不動版本，少掉的線軟刪除。"""
    rev = _revisions(conn, symbol)[0]
    if rev != base_rev:
        raise RevisionConflict(base_rev, rev)
    wanted = {item.id.lower(): item for item in items}
    if len(wanted) != len(items):
        raise ValueError("線條 id 不得重複")
    stamp = now.isoformat(timespec="seconds")
    current = _live_ids(conn, symbol)
    for item_id in current:
        if item_id.lower() not in wanted:
            _remove(conn, symbol, item_id, None, stamp)
    for item in items:
        row = _row(conn, symbol, item.id)
        if row is None or row["deleted_at"] is not None or json.loads(row["body"]) != item.to_contract():
            _write(conn, symbol, item, None, stamp)


def clear(conn: sqlite3.Connection, symbol: str, now: datetime) -> int | None:
    """刪除全部線條；原本就沒有時回 None，否則回新版本。"""
    current = _live_ids(conn, symbol)
    for item_id in current:
        _remove(conn, symbol, item_id, None, now.isoformat(timespec="seconds"))
    return _revisions(conn, symbol)[0] if current else None


def _live_ids(conn: sqlite3.Connection, symbol: str) -> list[str]:
    rows = conn.execute("SELECT id FROM drawing_items WHERE symbol=? AND deleted_at IS NULL ORDER BY seq", (symbol,))
    return [row["id"] for row in rows]


def _check_limit(conn: sqlite3.Connection, symbol: str) -> None:
    if len(_live_ids(conn, symbol)) > MAX_DRAWINGS:
        raise ValueError(f"每檔最多 {MAX_DRAWINGS} 條線")


def _purge(conn: sqlite3.Connection, symbol: str, now: datetime) -> None:
    """清掉過期的刪除紀錄，並記下最大版本：比它舊的增量請求會漏掉這些刪除，要改回全量。"""
    limit = (now - timedelta(days=TOMBSTONE_DAYS)).isoformat(timespec="seconds")
    expired = conn.execute(
        "SELECT MAX(rev) AS rev FROM drawing_items WHERE symbol=? AND deleted_at IS NOT NULL AND deleted_at<?",
        (symbol, limit),
    ).fetchone()["rev"]
    if expired is None:
        return
    conn.execute("UPDATE drawing_revisions SET purged_rev=MAX(purged_rev, ?) WHERE symbol=?", (expired, symbol))
    conn.execute(
        "DELETE FROM drawing_items WHERE symbol=? AND deleted_at IS NOT NULL AND deleted_at<?", (symbol, limit)
    )
