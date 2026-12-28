"""使用者資料存取層（PostgreSQL `app` schema）：自選股、版面、線條、回測紀錄、偏好。

`UserStateStore` 一律先綁定使用者才能查，SQL 都帶 `user_id`：別人的資料等同不存在。
跨使用者的操作（盤中名單）只在 `UserStates`；回測的認領與結案在 `backtests.runs.RunQueue`。
寫入前一律以契約模型重新驗證；找不到時讀取／更新回 None、刪除回 False。
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from psycopg import sql

from kstock.config.settings import Settings
from kstock.db import Database, open_database
from kstock.userstate import drawing_ops
from kstock.userstate.backtests.runs import UserRuns
from kstock.userstate.contract import ContractModel, dump_json
from kstock.userstate.models import DrawingOp, DrawingOpsResponse, DrawingSet, Layout, Preference, Watchlist

TAIPEI = ZoneInfo("Asia/Taipei")
_ON_READ = {"skip_catalog": True}

ModelT = TypeVar("ModelT", bound=ContractModel)


def _taipei_now() -> datetime:
    return datetime.now(TAIPEI)


def _validated(model: type[ModelT], document: ModelT | Mapping[str, Any]) -> ModelT:
    # 模型實例也重新驗證：建立後可能被原地改壞。
    if isinstance(document, ContractModel):
        document = document.to_contract()
    return model.model_validate(document)


def _load(model: type[ModelT], body: str) -> ModelT:
    return model.model_validate_json(body, context=_ON_READ)


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.astimezone(TAIPEI).isoformat(timespec="seconds")


class UserStates:
    """所有使用者的資料入口：`of(user_id)` 取得某一位的存取層。可跨執行緒共用。"""

    def __init__(self, settings: Settings, *, clock: Callable[[], datetime] = _taipei_now) -> None:
        self._settings = settings
        self._clock = clock

    @property
    def database(self) -> Database:
        return open_database(self._settings)

    def of(self, user_id: str) -> UserStateStore:
        return UserStateStore(self, user_id)

    def now(self) -> datetime:
        moment = self._clock()
        if moment.utcoffset() is None:
            raise ValueError("clock 必須回傳帶時區的時間")
        return moment.astimezone(TAIPEI)

    def watched_symbols(self) -> list[list[str]]:
        """每位使用者自選股的代碼（依清單與成員順序，不重複）；停用的帳號不算。"""
        with self.database.connection() as conn:
            rows = conn.execute(
                "SELECT w.user_id, w.body -> 'symbols' AS symbols FROM app.watchlists w "
                "JOIN app.users u ON u.id = w.user_id WHERE u.disabled_at IS NULL ORDER BY u.seq, w.seq"
            ).fetchall()
        watched: dict[Any, dict[str, None]] = {}
        for row in rows:
            watched.setdefault(row["user_id"], {}).update(dict.fromkeys(row["symbols"]))
        return [list(symbols) for symbols in watched.values()]

    def watchlist_members(self, wanted: Collection[tuple[str, str]]) -> dict[tuple[str, str], list[str]]:
        """（帳號, 清單）→ 成員。不是本人的、已刪除的清單與停用的帳號不會出現在結果裡。"""
        if not wanted:
            return {}
        users, lists = zip(*wanted, strict=True)
        with self.database.connection() as conn:
            rows = conn.execute(
                "SELECT w.user_id::text AS user_id, w.id::text AS id, w.body -> 'symbols' AS symbols "
                "FROM unnest(%s::uuid[], %s::uuid[]) AS q (user_id, id) "
                "JOIN app.watchlists w ON w.user_id = q.user_id AND w.id = q.id "
                "JOIN app.users u ON u.id = w.user_id WHERE u.disabled_at IS NULL",
                (list(users), list(lists)),
            ).fetchall()
        return {(row["user_id"], row["id"]): row["symbols"] for row in rows}


class UserStateStore:
    """一位使用者的資料；由 `UserStates.of` 建立。"""

    def __init__(self, states: UserStates, user_id: str) -> None:
        self._states = states
        self.user_id = user_id

    @property
    def _database(self) -> Database:
        return self._states.database

    # ── 以契約本體整份存放的資料 ──（table 只由本類別的常數傳入）

    def _get(self, table: str, document_id: str, model: type[ModelT]) -> ModelT | None:
        query = sql.SQL("SELECT body::text AS body FROM {} WHERE user_id = %s AND id = %s").format(sql.Identifier("app", table))
        with self._database.connection() as conn:
            row = conn.execute(query, (self.user_id, document_id)).fetchone()
        return _load(model, row["body"]) if row else None

    def _list(self, table: str, model: type[ModelT]) -> list[ModelT]:
        query = sql.SQL("SELECT body::text AS body FROM {} WHERE user_id = %s ORDER BY seq").format(sql.Identifier("app", table))
        with self._database.connection() as conn:
            rows = conn.execute(query, (self.user_id,)).fetchall()
        return [_load(model, row["body"]) for row in rows]

    def _upsert(self, table: str, document_id: str, document: ContractModel) -> None:
        query = sql.SQL(
            "INSERT INTO {} (user_id, id, body) VALUES (%s, %s, %s::jsonb) "
            "ON CONFLICT (user_id, id) DO UPDATE SET body = excluded.body"
        ).format(sql.Identifier("app", table))
        with self._database.connection() as conn:
            conn.execute(query, (self.user_id, document_id, dump_json(document)))

    def _delete(self, table: str, document_id: str) -> bool:
        query = sql.SQL("DELETE FROM {} WHERE user_id = %s AND id = %s").format(sql.Identifier("app", table))
        with self._database.connection() as conn:
            return conn.execute(query, (self.user_id, document_id)).rowcount > 0

    # ── 自選股 ──

    def list_watchlists(self) -> list[Watchlist]:
        return self._list("watchlists", Watchlist)

    def get_watchlist(self, watchlist_id: str) -> Watchlist | None:
        return self._get("watchlists", watchlist_id, Watchlist)

    def put_watchlist(self, document: Watchlist | Mapping[str, Any]) -> Watchlist:
        watchlist = _validated(Watchlist, document)
        self._upsert("watchlists", watchlist.id, watchlist)
        return watchlist

    def delete_watchlist(self, watchlist_id: str) -> bool:
        return self._delete("watchlists", watchlist_id)

    # ── 版面 ──

    def list_layouts(self) -> list[Layout]:
        return self._list("layouts", Layout)

    def get_layout(self, layout_id: str) -> Layout | None:
        return self._get("layouts", layout_id, Layout)

    def put_layout(self, document: Layout | Mapping[str, Any]) -> Layout:
        layout = _validated(Layout, document)
        self._upsert("layouts", layout.id, layout)
        return layout

    def delete_layout(self, layout_id: str) -> bool:
        return self._delete("layouts", layout_id)

    # ── 線條（一條線一列；規則見 drawing_ops）──

    def _scope(self, symbol: str) -> drawing_ops.Scope:
        return drawing_ops.Scope(self.user_id, symbol)

    def get_drawings(self, symbol: str, since_rev: int | None = None) -> DrawingSet:
        """沒有資料時回版本 0 的空集合。"""
        with self._database.transaction(snapshot=True) as conn:  # 版本與內容取自同一個快照
            return drawing_ops.read(conn, self._scope(symbol), since_rev)

    def apply_drawing_ops(self, symbol: str, ops: Sequence[DrawingOp | Mapping[str, Any]]) -> DrawingOpsResponse:
        """逐條套用；衝突不影響其他條。批次規則不符或超過每檔上限時拋 ValueError，整批不寫。"""
        validated = [_validated(DrawingOp, op) for op in ops]
        with self._database.transaction() as conn:
            rev, results = drawing_ops.apply(conn, self._scope(symbol), validated, self._states.now())
        return DrawingOpsResponse(symbol=symbol, rev=rev, results=results)

    def put_drawings(self, symbol: str, document: DrawingSet | Mapping[str, Any], *, base_rev: int) -> DrawingSet:
        """整組取代；`base_rev` 不是目前版本時拋 RevisionConflict。"""
        drawings = _validated(DrawingSet, document)
        if drawings.symbol != symbol:
            raise ValueError(f"本體的 symbol {drawings.symbol!r} 與指定的 {symbol!r} 不符")
        with self._database.transaction() as conn:
            drawing_ops.replace(conn, self._scope(symbol), drawings.items, base_rev, self._states.now())
            return drawing_ops.read(conn, self._scope(symbol))

    def delete_drawings(self, symbol: str) -> int | None:
        """刪除全部線條，回新版本；原本就沒有時回 None。"""
        with self._database.transaction() as conn:
            return drawing_ops.clear(conn, self._scope(symbol), self._states.now())

    # ── 偏好（指標樣版、主題等；內容由前端解讀）──

    def get_preference(self, key: str) -> Preference:
        """沒存過時 `value` 與 `updated_at` 都是 None。"""
        with self._database.connection() as conn:
            row = conn.execute(
                "SELECT value, updated_at FROM app.preferences WHERE user_id = %s AND key = %s", (self.user_id, key)
            ).fetchone()
        value, moment = (row["value"], row["updated_at"]) if row else (None, None)
        return Preference(key=key, value=value, updated_at=_iso(moment))

    def put_preference(self, key: str, value: Any) -> Preference:
        now = self._states.now()
        with self._database.connection() as conn:
            conn.execute(
                "INSERT INTO app.preferences (user_id, key, value, updated_at) VALUES (%s, %s, %s::jsonb, %s) "
                "ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (self.user_id, key, dump_json(value), now),
            )
        return Preference(key=key, value=value, updated_at=_iso(now))

    # ── 回測紀錄 ──

    @property
    def backtests(self) -> UserRuns:
        return UserRuns(self._database, self.user_id, self._states.now())
