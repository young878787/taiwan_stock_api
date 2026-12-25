"""線條逐條同步的規則與 SQL（設計文件 §6.1「線條逐條同步」）；交易與連線由 `UserStateStore` 負責。

所有函式都以 `Scope`（使用者＋標的）為對象，SQL 一律帶 `user_id`。寫入前先 `lock`：同一個人同一檔的
寫入因此排隊，讀後改不會被插隊。每檔一個單調遞增的 `rev`；每次有效寫入加 1 並記在被改的線上，所以「線在 base_rev 之後被改過」
等價於 `row.rev > base_rev`。刪除是軟刪除，留 `TOMBSTONE_DAYS` 天供增量同步。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from kstock.db.pool import Connection
from kstock.userstate.contract import dump_json
from kstock.userstate.models import MAX_DRAWINGS, DrawingItem, DrawingOp, DrawingOpResult, DrawingSet

TOMBSTONE_DAYS = 30


class RevisionConflict(ValueError):
    """整組覆寫的 base_rev 不是目前版本。"""

    def __init__(self, base_rev: int, rev: int) -> None:
        super().__init__(f"線條已更新到第 {rev} 版，不能以第 {base_rev} 版為基礎整組覆寫")
        self.rev = rev


class Scope(NamedTuple):
    user_id: str
    symbol: str


def _load(body: str) -> DrawingItem:
    return DrawingItem.model_validate_json(body)


def lock(conn: Connection, scope: Scope) -> None:
    """取得這個人這一檔的寫入權，直到交易結束。"""
    conn.execute(
        "INSERT INTO app.drawing_revisions (user_id, symbol, rev) VALUES (%s, %s, 0) ON CONFLICT DO NOTHING", scope
    )
    conn.execute("SELECT 1 FROM app.drawing_revisions WHERE user_id = %s AND symbol = %s FOR UPDATE", scope)


def _revisions(conn: Connection, scope: Scope) -> tuple[int, int]:
    """（目前版本, 已清掉的刪除紀錄中最大的版本）。"""
    row = conn.execute(
        "SELECT rev, purged_rev FROM app.drawing_revisions WHERE user_id = %s AND symbol = %s", scope
    ).fetchone()
    return (row["rev"], row["purged_rev"]) if row else (0, 0)


def _next_rev(conn: Connection, scope: Scope) -> int:
    row = conn.execute(
        "UPDATE app.drawing_revisions SET rev = rev + 1 WHERE user_id = %s AND symbol = %s RETURNING rev", scope
    ).fetchone()
    return row["rev"]


def _row(conn: Connection, scope: Scope, item_id: str) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT body::text AS body, rev, last_op_id, deleted_at FROM app.drawing_items "
        "WHERE user_id = %s AND symbol = %s AND id = %s",
        (*scope, item_id),
    ).fetchone()


def read(conn: Connection, scope: Scope, since_rev: int | None = None) -> DrawingSet:
    """全量或增量。增量不可靠時（刪除紀錄已清掉、前端版本比伺服器新）回全量。"""
    rev, purged = _revisions(conn, scope)
    document = {"schema_version": 2, "symbol": scope.symbol, "interval": "1d", "rev": rev}
    incremental = since_rev is not None and purged <= since_rev <= rev
    rows = conn.execute(
        "SELECT body::text AS body, deleted_at FROM app.drawing_items "
        "WHERE user_id = %s AND symbol = %s AND rev > %s ORDER BY seq",
        (*scope, since_rev if incremental else 0),
    ).fetchall()
    items = [_load(row["body"]) for row in rows if row["deleted_at"] is None]
    if not incremental:
        return DrawingSet(**document, items=items)
    deleted = [_load(row["body"]).id for row in rows if row["deleted_at"] is not None]
    return DrawingSet(**document, since_rev=since_rev, items=items, deleted=deleted)


def _write(conn: Connection, scope: Scope, item: DrawingItem, op_id: str | None, now: datetime) -> int:
    rev = _next_rev(conn, scope)
    conn.execute(
        "INSERT INTO app.drawing_items (user_id, symbol, id, body, rev, last_op_id, updated_at) "
        "VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s) "
        "ON CONFLICT (user_id, symbol, id) DO UPDATE SET body = excluded.body, rev = excluded.rev, "
        "last_op_id = excluded.last_op_id, updated_at = excluded.updated_at, deleted_at = NULL",
        (*scope, item.id, dump_json(item), rev, op_id, now),
    )
    return rev


def _remove(conn: Connection, scope: Scope, item_id: str, op_id: str | None, now: datetime) -> int:
    rev = _next_rev(conn, scope)
    conn.execute(
        "UPDATE app.drawing_items SET rev = %s, last_op_id = %s, deleted_at = %s, updated_at = %s "
        "WHERE user_id = %s AND symbol = %s AND id = %s",
        (rev, op_id, now, now, *scope, item_id),
    )
    return rev


def _apply_one(conn: Connection, scope: Scope, op: DrawingOp, now: datetime) -> DrawingOpResult:
    item_id = op.target_id
    row = _row(conn, scope, item_id)

    def result(status: str, rev: int, **extra) -> DrawingOpResult:
        return DrawingOpResult(op_id=op.op_id, id=item_id, status=status, rev=rev, **extra)

    if row is not None:
        if row["last_op_id"] is not None and str(row["last_op_id"]) == op.op_id.lower():
            return result("duplicate", row["rev"])
        gone = row["deleted_at"] is not None
        if op.type == "delete" and gone:
            return result("applied", row["rev"])
        if row["rev"] > op.base_rev:
            return result("conflict", row["rev"], **({} if gone else {"item": _load(row["body"])}))
    if op.type == "put":
        return result("applied", _write(conn, scope, op.item, op.op_id, now))
    return result("applied", _remove(conn, scope, item_id, op.op_id, now) if row is not None else 0)


def apply(conn: Connection, scope: Scope, ops: Sequence[DrawingOp], now: datetime) -> tuple[int, list[DrawingOpResult]]:
    """逐條套用；回傳目前版本與每條結果。違反批次規則時拋 ValueError（呼叫端整批回滾）。"""
    targets = [op.target_id.lower() for op in ops]
    if len(set(targets)) != len(targets):
        raise ValueError("同一批操作不得重複指定同一條線")
    lock(conn, scope)
    _purge(conn, scope, now)
    results = [_apply_one(conn, scope, op, now) for op in ops]
    if len(_live_ids(conn, scope)) > MAX_DRAWINGS:
        raise ValueError(f"每檔最多 {MAX_DRAWINGS} 條線")
    return _revisions(conn, scope)[0], results


def replace(conn: Connection, scope: Scope, items: Sequence[DrawingItem], base_rev: int, now: datetime) -> None:
    """整組取代：內容沒變的線不動版本，少掉的線軟刪除。"""
    lock(conn, scope)
    rev = _revisions(conn, scope)[0]
    if rev != base_rev:
        raise RevisionConflict(base_rev, rev)
    wanted = {item.id.lower(): item for item in items}
    if len(wanted) != len(items):
        raise ValueError("線條 id 不得重複")
    for item_id in _live_ids(conn, scope):
        if item_id not in wanted:
            _remove(conn, scope, item_id, None, now)
    for item in items:
        row = _row(conn, scope, item.id)
        if row is None or row["deleted_at"] is not None or json.loads(row["body"]) != item.to_contract():
            _write(conn, scope, item, None, now)


def clear(conn: Connection, scope: Scope, now: datetime) -> int | None:
    """刪除全部線條；原本就沒有時回 None，否則回新版本。"""
    lock(conn, scope)
    current = _live_ids(conn, scope)
    for item_id in current:
        _remove(conn, scope, item_id, None, now)
    return _revisions(conn, scope)[0] if current else None


def _live_ids(conn: Connection, scope: Scope) -> list[str]:
    rows = conn.execute(
        "SELECT id FROM app.drawing_items WHERE user_id = %s AND symbol = %s AND deleted_at IS NULL ORDER BY seq", scope
    )
    return [str(row["id"]) for row in rows]


def _purge(conn: Connection, scope: Scope, now: datetime) -> None:
    """清掉過期的刪除紀錄，並記下最大版本：比它舊的增量請求會漏掉這些刪除，要改回全量。"""
    limit = now - timedelta(days=TOMBSTONE_DAYS)
    row = conn.execute(
        "WITH gone AS (DELETE FROM app.drawing_items WHERE user_id = %s AND symbol = %s AND deleted_at < %s RETURNING rev) "
        "SELECT max(rev) AS rev FROM gone",
        (*scope, limit),
    ).fetchone()
    if row["rev"] is not None:
        conn.execute(
            "UPDATE app.drawing_revisions SET purged_rev = greatest(purged_rev, %s) WHERE user_id = %s AND symbol = %s",
            (row["rev"], *scope),
        )
