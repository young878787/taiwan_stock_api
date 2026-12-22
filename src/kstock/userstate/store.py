"""使用者狀態存取層（data/app.sqlite3）：自選股、版面、線條、回測紀錄。

每次操作開一條連線（FastAPI threadpool 與多程序皆安全），WAL＋busy_timeout。
寫入前一律以契約模型重新驗證；找不到時讀取／更新回 None、刪除回 False。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter

from kstock.config.settings import settings
from kstock.userstate import drawing_ops
from kstock.userstate.backtest_models import BacktestJob, BacktestResult, JobError, JobState, StrategySpec
from kstock.userstate.contract import ContractModel, DataVersion, Sha256Hex, UuidStr
from kstock.userstate.migrations import MIGRATIONS, Migration, enable_wal, migrate, transaction
from kstock.userstate.models import DrawingOp, DrawingOpsResponse, DrawingSet, Layout, Watchlist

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


def default_db_path() -> Path:
    return settings.app_db_path


def open_user_state(path: Path | None = None) -> UserStateStore:
    return UserStateStore(path if path is not None else default_db_path())


def _taipei_now() -> datetime:
    return datetime.now(TAIPEI)


def _validated(model: type[ModelT], document: ModelT | Mapping[str, Any]) -> ModelT:
    # 模型實例也重新驗證：建立後可能被原地改壞。
    if isinstance(document, ContractModel):
        document = document.to_contract()
    return model.model_validate(document)


def _dump(model: ContractModel) -> str:
    return json.dumps(model.to_contract(), ensure_ascii=False, allow_nan=False)


def _load(model: type[ModelT], body: str) -> ModelT:
    return model.model_validate_json(body, context=_ON_READ)


def _to_run(row: sqlite3.Row) -> BacktestRun:
    return BacktestRun(
        job_id=row["job_id"],
        state=row["state"],
        spec=_load(StrategySpec, row["spec"]),
        spec_hash=row["spec_hash"],
        data_version=row["data_version"],
        request_id=row["request_id"],
        submitted_at=row["submitted_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        result=_load(BacktestResult, row["result"]) if row["result"] else None,
        error=_load(JobError, row["error"]) if row["error"] else None,
    )


class UserStateStore:
    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], datetime] = _taipei_now,
        migrations: Sequence[Migration] = MIGRATIONS,
        busy_timeout: float = 10.0,
    ) -> None:
        self.path = Path(path)
        self._clock = clock
        self._busy_timeout = busy_timeout
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            enable_wal(conn, busy_timeout)
            migrate(conn, migrations)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=self._busy_timeout, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._connect() as conn, transaction(conn):
            yield conn

    def _moment(self) -> datetime:
        moment = self._clock()
        if moment.utcoffset() is None:
            raise ValueError("clock 必須回傳帶時區的時間")
        return moment.astimezone(TAIPEI)

    def _now(self) -> str:
        return self._moment().isoformat(timespec="seconds")

    # ── 以契約本體整份存放的資料 ──（table／key 只由本類別的常數傳入）

    def _get(self, table: str, key: str, value: str, model: type[ModelT]) -> ModelT | None:
        with self._connect() as conn:
            row = conn.execute(f"SELECT body FROM {table} WHERE {key}=?", (value,)).fetchone()
        return _load(model, row["body"]) if row else None

    def _list(self, table: str, model: type[ModelT]) -> list[ModelT]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT body FROM {table} ORDER BY seq").fetchall()
        return [_load(model, row["body"]) for row in rows]

    def _upsert(self, table: str, key: str, value: str, document: ContractModel) -> None:
        with self._write() as conn:
            conn.execute(
                f"INSERT INTO {table} ({key}, body) VALUES (?, ?) ON CONFLICT({key}) DO UPDATE SET body=excluded.body",
                (value, _dump(document)),
            )

    def _delete(self, table: str, key: str, value: str) -> bool:
        with self._write() as conn:
            return conn.execute(f"DELETE FROM {table} WHERE {key}=?", (value,)).rowcount > 0

    # ── 自選股 ──

    def list_watchlists(self) -> list[Watchlist]:
        return self._list("watchlists", Watchlist)

    def get_watchlist(self, watchlist_id: str) -> Watchlist | None:
        return self._get("watchlists", "id", watchlist_id, Watchlist)

    def put_watchlist(self, document: Watchlist | Mapping[str, Any]) -> Watchlist:
        watchlist = _validated(Watchlist, document)
        self._upsert("watchlists", "id", watchlist.id, watchlist)
        return watchlist

    def delete_watchlist(self, watchlist_id: str) -> bool:
        return self._delete("watchlists", "id", watchlist_id)

    # ── 版面 ──

    def list_layouts(self) -> list[Layout]:
        return self._list("layouts", Layout)

    def get_layout(self, layout_id: str) -> Layout | None:
        return self._get("layouts", "id", layout_id, Layout)

    def put_layout(self, document: Layout | Mapping[str, Any]) -> Layout:
        layout = _validated(Layout, document)
        self._upsert("layouts", "id", layout.id, layout)
        return layout

    def delete_layout(self, layout_id: str) -> bool:
        return self._delete("layouts", "id", layout_id)

    # ── 線條（一條線一列；規則見 drawing_ops）──

    def get_drawings(self, symbol: str, since_rev: int | None = None) -> DrawingSet:
        """沒有資料時回版本 0 的空集合。"""
        with self._connect() as conn:
            conn.execute("BEGIN")  # 版本與內容取自同一個快照
            return drawing_ops.read(conn, symbol, since_rev)

    def apply_drawing_ops(self, symbol: str, ops: Sequence[DrawingOp | Mapping[str, Any]]) -> DrawingOpsResponse:
        """逐條套用；衝突不影響其他條。批次規則不符或超過每檔上限時拋 ValueError，整批不寫。"""
        validated = [_validated(DrawingOp, op) for op in ops]
        with self._write() as conn:
            rev, results = drawing_ops.apply(conn, symbol, validated, self._moment())
        return DrawingOpsResponse(symbol=symbol, rev=rev, results=results)

    def put_drawings(self, symbol: str, document: DrawingSet | Mapping[str, Any], *, base_rev: int) -> DrawingSet:
        """整組取代；`base_rev` 不是目前版本時拋 RevisionConflict。"""
        drawings = _validated(DrawingSet, document)
        if drawings.symbol != symbol:
            raise ValueError(f"本體的 symbol {drawings.symbol!r} 與指定的 {symbol!r} 不符")
        with self._write() as conn:
            drawing_ops.replace(conn, symbol, drawings.items, base_rev, self._moment())
            return drawing_ops.read(conn, symbol)

    def delete_drawings(self, symbol: str) -> int | None:
        """刪除全部線條，回新版本；原本就沒有時回 None。"""
        with self._write() as conn:
            return drawing_ops.clear(conn, symbol, self._moment())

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
        run = BacktestRun(
            job_id=TypeAdapter(UuidStr).validate_python(job_id if job_id is not None else str(uuid.uuid4())),
            state="queued",
            spec=_validated(StrategySpec, spec),
            spec_hash=TypeAdapter(Sha256Hex).validate_python(spec_hash),
            data_version=TypeAdapter(DataVersion | None).validate_python(data_version),
            request_id=request_id,
            submitted_at=self._now(),
            started_at=None,
            finished_at=None,
            result=None,
            error=None,
        )
        try:
            with self._write() as conn:
                conn.execute(
                    "INSERT INTO backtest_runs (job_id, state, spec, spec_hash, data_version, request_id, submitted_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (run.job_id, run.state, _dump(run.spec), run.spec_hash, run.data_version, request_id, run.submitted_at),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"job_id {run.job_id} 已存在") from exc
        return run

    def get_backtest_run(self, job_id: str) -> BacktestRun | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM backtest_runs WHERE job_id=?", (job_id,)).fetchone()
        return _to_run(row) if row else None

    def list_backtest_runs(self, *, state: JobState | None = None, limit: int = 100) -> list[BacktestRun]:
        """最新建立的在前。"""
        if limit < 1:
            raise ValueError("limit 須 ≥ 1")
        where, parameters = ("WHERE state=?", (state,)) if state is not None else ("", ())
        with self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM backtest_runs {where} ORDER BY seq DESC LIMIT ?", (*parameters, limit)).fetchall()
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
        result_json = _dump(_validated(BacktestResult, result)) if result is not None else None
        error_json = _dump(_validated(JobError, error)) if error is not None else None
        TypeAdapter(DataVersion | None).validate_python(data_version)

        with self._write() as conn:
            row = conn.execute("SELECT state FROM backtest_runs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                return None
            if state not in _TRANSITIONS.get(row["state"], set()):
                raise InvalidTransition(f"回測 {job_id} 不能由 {row['state']} 轉為 {state}")
            now = self._now()
            conn.execute(
                "UPDATE backtest_runs SET state=?, started_at=COALESCE(?, started_at), finished_at=?,"
                " result=?, error=?, data_version=COALESCE(?, data_version) WHERE job_id=?",
                (
                    state,
                    now if state == "running" else None,
                    now if state in ("done", "failed") else None,
                    result_json,
                    error_json,
                    data_version,
                    job_id,
                ),
            )
            return _to_run(conn.execute("SELECT * FROM backtest_runs WHERE job_id=?", (job_id,)).fetchone())

    def fail_interrupted_runs(self) -> int:
        """服務啟動時呼叫：殘留的 queued／running 改為 failed，回傳筆數。

        只能在沒有其他程序正在跑回測時呼叫（單一 API 程序的啟動階段）。
        """
        with self._write() as conn:
            return conn.execute(
                "UPDATE backtest_runs SET state='failed', finished_at=?, error=? WHERE state IN ('queued', 'running')",
                (self._now(), _dump(_INTERRUPTED)),
            ).rowcount
