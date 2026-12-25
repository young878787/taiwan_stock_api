"""使用者資料存取層（PostgreSQL `app` schema）：自選股、版面、線條、回測紀錄、偏好。

`UserStateStore` 一律先綁定使用者才能查，SQL 都帶 `user_id`：別人的資料等同不存在。
跨使用者的操作（盤中名單、啟動時回收中斷的回測）只在 `UserStates`。
寫入前一律以契約模型重新驗證；找不到時讀取／更新回 None、刪除回 False。
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from psycopg import sql
from psycopg.errors import UniqueViolation
from pydantic import TypeAdapter

from kstock.config.settings import Settings
from kstock.db import Database, open_database
from kstock.userstate import drawing_ops
from kstock.userstate.backtest_models import BacktestJob, BacktestResult, JobError, JobState, StrategySpec
from kstock.userstate.contract import ContractModel, DataVersion, Sha256Hex, UuidStr, dump_json
from kstock.userstate.models import DrawingOp, DrawingOpsResponse, DrawingSet, Layout, Preference, Watchlist

TAIPEI = ZoneInfo("Asia/Taipei")
_ON_READ = {"skip_catalog": True}
_TRANSITIONS = {"queued": {"running", "failed"}, "running": {"done", "failed"}}
_INTERRUPTED = JobError(error_type="bug", message="回測中斷：服務重啟時仍在排隊或執行中")

ModelT = TypeVar("ModelT", bound=ContractModel)


class InvalidTransition(ValueError):
    """回測狀態只能 queued → running → done／failed（queued 可直接 failed）。"""


@dataclass(frozen=True)
class BacktestRun:
    job_id: str
    state: JobState
    spec: StrategySpec
    spec_hash: str
    data_version: str | None
    request_id: str | None
    submitted_at: str
    started_at: str | None
    finished_at: str | None
    result: BacktestResult | None
    error: JobError | None

    def to_job(self) -> BacktestJob:
        """轉成 API 回應（契約不含 spec_hash、data_version 欄位）。"""
        document = {
            "job_id": self.job_id,
            "state": self.state,
            "submitted_at": self.submitted_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "spec": self.spec.to_contract(),
            "error": self.error.to_contract() if self.error else None,
            "result": self.result.to_contract() if self.result else None,
        }
        if self.request_id is not None:
            document["request_id"] = self.request_id
        return BacktestJob.model_validate(document)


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


_RUN_COLUMNS = (
    "job_id, state, spec::text AS spec, spec_hash, data_version, request_id, submitted_at, started_at, finished_at, "
    "result::text AS result, error::text AS error"
)


def _to_run(row: Mapping[str, Any]) -> BacktestRun:
    return BacktestRun(
        job_id=str(row["job_id"]),
        state=row["state"],
        spec=_load(StrategySpec, row["spec"]),
        spec_hash=row["spec_hash"],
        data_version=row["data_version"],
        request_id=row["request_id"],
        submitted_at=_iso(row["submitted_at"]),
        started_at=_iso(row["started_at"]),
        finished_at=_iso(row["finished_at"]),
        result=_load(BacktestResult, row["result"]) if row["result"] else None,
        error=_load(JobError, row["error"]) if row["error"] else None,
    )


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

    def fail_interrupted_runs(self) -> int:
        """服務啟動時呼叫：殘留的 queued／running 改為 failed，回傳筆數。

        只能在沒有其他程序正在跑回測時呼叫（單一 API 程序的啟動階段）。
        """
        with self.database.connection() as conn:
            return conn.execute(
                "UPDATE app.backtest_runs SET state = 'failed', finished_at = %s, error = %s::jsonb "
                "WHERE state IN ('queued', 'running')",
                (self.now(), dump_json(_INTERRUPTED)),
            ).rowcount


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

    def create_backtest_run(
        self,
        spec: StrategySpec | Mapping[str, Any],
        *,
        spec_hash: str,
        data_version: str | None = None,
        request_id: str | None = None,
        job_id: str | None = None,
    ) -> BacktestRun:
        """建立 queued 紀錄；spec_hash 由呼叫端依 backtest_result 契約的正規化規則計算。"""
        submitted = self._states.now()
        run = BacktestRun(
            job_id=TypeAdapter(UuidStr).validate_python(job_id if job_id is not None else str(uuid.uuid4())),
            state="queued",
            spec=_validated(StrategySpec, spec),
            spec_hash=TypeAdapter(Sha256Hex).validate_python(spec_hash),
            data_version=TypeAdapter(DataVersion | None).validate_python(data_version),
            request_id=request_id,
            submitted_at=_iso(submitted),
            started_at=None,
            finished_at=None,
            result=None,
            error=None,
        )
        try:
            with self._database.connection() as conn:
                conn.execute(
                    "INSERT INTO app.backtest_runs "
                    "(user_id, job_id, state, spec, spec_hash, data_version, request_id, submitted_at) "
                    "VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s)",
                    (self.user_id, run.job_id, run.state, dump_json(run.spec), run.spec_hash, run.data_version, request_id,
                     submitted),
                )
        except UniqueViolation as exc:
            raise ValueError(f"job_id {run.job_id} 已存在") from exc
        return run

    def get_backtest_run(self, job_id: str) -> BacktestRun | None:
        with self._database.connection() as conn:
            row = conn.execute(
                f"SELECT {_RUN_COLUMNS} FROM app.backtest_runs WHERE user_id = %s AND job_id = %s", (self.user_id, job_id)
            ).fetchone()
        return _to_run(row) if row else None

    def list_backtest_runs(self, *, state: JobState | None = None, limit: int = 100) -> list[BacktestRun]:
        """最新建立的在前。"""
        if limit < 1:
            raise ValueError("limit 須 ≥ 1")
        with self._database.connection() as conn:
            rows = conn.execute(
                f"SELECT {_RUN_COLUMNS} FROM app.backtest_runs WHERE user_id = %s AND state = coalesce(%s, state) "
                "ORDER BY seq DESC LIMIT %s",
                (self.user_id, state, limit),
            ).fetchall()
        return [_to_run(row) for row in rows]

    def update_backtest_run(
        self,
        job_id: str,
        state: JobState,
        *,
        result: BacktestResult | Mapping[str, Any] | None = None,
        error: JobError | Mapping[str, Any] | None = None,
        data_version: str | None = None,
    ) -> BacktestRun | None:
        """轉移狀態並記時間。done 必須且只有它能附 result；failed 同理附 error。"""
        if (state == "done") != (result is not None):
            raise ValueError("result 只在 state=done 時提供，且必須提供")
        if (state == "failed") != (error is not None):
            raise ValueError("error 只在 state=failed 時提供，且必須提供")
        result_json = dump_json(_validated(BacktestResult, result)) if result is not None else None
        error_json = dump_json(_validated(JobError, error)) if error is not None else None
        TypeAdapter(DataVersion | None).validate_python(data_version)

        with self._database.transaction() as conn:
            current = conn.execute(
                "SELECT state FROM app.backtest_runs WHERE user_id = %s AND job_id = %s FOR UPDATE", (self.user_id, job_id)
            ).fetchone()
            if current is None:
                return None
            if state not in _TRANSITIONS.get(current["state"], set()):
                raise InvalidTransition(f"回測 {job_id} 不能由 {current['state']} 轉為 {state}")
            now = self._states.now()
            row = conn.execute(
                "UPDATE app.backtest_runs SET state = %s, started_at = coalesce(%s, started_at), finished_at = %s, "
                "result = %s::jsonb, error = %s::jsonb, data_version = coalesce(%s, data_version) "
                f"WHERE user_id = %s AND job_id = %s RETURNING {_RUN_COLUMNS}",
                (
                    state,
                    now if state == "running" else None,
                    now if state in ("done", "failed") else None,
                    result_json,
                    error_json,
                    data_version,
                    self.user_id,
                    job_id,
                ),
            ).fetchone()
            return _to_run(row)
