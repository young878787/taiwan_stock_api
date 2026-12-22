"""`ops.sqlite3` 的 `job_run` 與維運狀態（元件名 `job_run`；`alert` 表屬 `kstock.obs.alerts`）。

一列代表一次排定的執行（`run_id` 不變，重試只累加 `attempt`），狀態機：
`scheduled → running → success｜retry_wait → running｜failed｜quarantined｜skipped_holiday`。

API 與 `kstock.ops` 用模組層的唯讀函式 `list_runs`／`job_statuses`；資料庫或資料表不存在時回空。
寫入端只有持有 collector 鎖的程序，唯一例外是 `add_rerun_request`。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from kstock.config.settings import Settings
from kstock.daemon.jobspec import JobSpec, load_jobs
from kstock.obs import Clock, isoformat_ms, new_run_id, now_taipei, opsdb
from kstock.obs.health import JobStatus

COMPONENT = "job_run"
_MIGRATIONS = [
    """
    CREATE TABLE job_run (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL UNIQUE,
        job TEXT NOT NULL,
        trade_date TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN
            ('scheduled', 'running', 'success', 'skipped_holiday', 'retry_wait', 'failed', 'quarantined')),
        trigger_kind TEXT NOT NULL CHECK (trigger_kind IN ('schedule', 'catch_up', 'chained', 'manual')),
        attempt INTEGER NOT NULL DEFAULT 0,
        throttled INTEGER NOT NULL DEFAULT 0,
        interrupted INTEGER NOT NULL DEFAULT 0,
        due_at TEXT NOT NULL,
        deadline_at TEXT,
        next_attempt_at TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        start_seq INTEGER,
        finish_seq INTEGER,
        error_type TEXT,
        rows INTEGER,
        message TEXT
    );
    CREATE INDEX job_run_slot ON job_run(job, trade_date);
    CREATE INDEX job_run_state ON job_run(state);
    CREATE TABLE daemon_state (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE rate_limit (job TEXT NOT NULL, at TEXT NOT NULL);
    CREATE TABLE rerun_request (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job TEXT NOT NULL,
        trade_date TEXT NOT NULL,
        requested_at TEXT NOT NULL,
        run_id TEXT
    );
    """
]
GAP_WINDOW = timedelta(days=30)  # 與補跑範圍相同：更早的缺口由覆蓋率報告負責
PENDING_STATES = ("scheduled", "running", "retry_wait")
# 失敗列之後同一工作、同一日期確認是休市（臨時停市改日曆後重跑），這筆失敗就不再算數
_CONFIRMED_CLOSED = (
    "EXISTS (SELECT 1 FROM job_run AS closed WHERE closed.job = job_run.job AND closed.trade_date = job_run.trade_date "
    "AND closed.state = 'skipped_holiday' AND closed.finish_seq > job_run.finish_seq)"
)
DONE_STATES = ("success", "skipped_holiday", "failed", "quarantined")
_NEXT_SEQ = "(SELECT coalesce(max(max(coalesce(start_seq, 0), coalesce(finish_seq, 0))), 0) + 1 FROM job_run)"


@dataclass(frozen=True)
class JobRun:
    id: int
    run_id: str
    job: str
    trade_date: date
    state: str
    trigger: str
    attempt: int
    throttled: int
    interrupted: bool
    due_at: datetime
    deadline_at: datetime | None
    next_attempt_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    start_seq: int | None
    finish_seq: int | None
    error_type: str | None
    rows: int | None
    message: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> JobRun:
        values = {name: row[name] for name in cls.__dataclass_fields__ if name != "trigger"}
        values["trigger"] = row["trigger_kind"]
        values["trade_date"] = date.fromisoformat(row["trade_date"])
        values["interrupted"] = bool(row["interrupted"])
        for name in ("due_at", "deadline_at", "next_attempt_at", "started_at", "finished_at"):
            values[name] = None if row[name] is None else datetime.fromisoformat(row[name])
        return cls(**values)


def _stamp(value: datetime | None) -> str | None:
    return None if value is None else isoformat_ms(value)


def _marks(items: Iterable) -> str:
    return ", ".join("?" for _ in items)


class RunStore:
    """持有一條連線（首次使用時開啟），只能在建立它的執行緒使用。"""

    def __init__(self, path: str | Path, *, clock: Clock | None = None, readonly: bool = False) -> None:
        self.path = Path(path)
        self.clock = clock
        self.readonly = readonly
        self._conn: sqlite3.Connection | None = None

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs) -> RunStore:
        return cls(opsdb.default_path(settings), **kwargs)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _now(self) -> str:
        return isoformat_ms(now_taipei(self.clock))

    def _writer(self) -> sqlite3.Connection:
        if self.readonly:
            raise RuntimeError("唯讀的 RunStore 不能寫入")
        if self._conn is None:
            conn = opsdb.connect(self.path)
            opsdb.migrate(conn, COMPONENT, _MIGRATIONS)
            self._conn = conn
        return self._conn

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with opsdb.transaction(self._writer()) as conn:
            yield conn

    def _query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        if not self.readonly:
            return self._writer().execute(sql, params).fetchall()
        if self._conn is None:
            try:
                self._conn = opsdb.connect(self.path, readonly=True)
            except opsdb.OpsDbMissing:
                return []
        if not self._conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'job_run'").fetchone():
            return []
        return self._conn.execute(sql, params).fetchall()

    def _runs(self, where: str, params: tuple = (), order: str = "id") -> list[JobRun]:
        return [JobRun.from_row(r) for r in self._query(f"SELECT * FROM job_run WHERE {where} ORDER BY {order}", params)]

    # ---------------------------------------------------------------- 建立與轉移

    def add(
        self,
        job: str,
        trade_date: date,
        trigger: str,
        *,
        due: datetime | None = None,
        deadline: datetime | None = None,
    ) -> str:
        with self._transaction() as conn:
            return self._insert(conn, job, trade_date, trigger, due, deadline)

    def _insert(self, conn, job, trade_date, trigger, due=None, deadline=None) -> str:
        now = now_taipei(self.clock)
        run_id = new_run_id(job, now)
        conn.execute(
            "INSERT INTO job_run(run_id, job, trade_date, state, trigger_kind, due_at, deadline_at, created_at) "
            "VALUES (?, ?, ?, 'scheduled', ?, ?, ?, ?)",
            (run_id, job, trade_date.isoformat(), trigger, _stamp(due or now), _stamp(deadline), _stamp(now)),
        )
        return run_id

    def add_skipped(self, job: str, trade_date: date, trigger: str = "schedule") -> str:
        """日曆顯示休市：不執行，直接記 `skipped_holiday`（`error_type` 留空，與工作回報的停市區分）。"""
        with self._transaction() as conn:
            run_id = self._insert(conn, job, trade_date, trigger)
            conn.execute(
                f"UPDATE job_run SET state = 'skipped_holiday', finished_at = ?, finish_seq = {_NEXT_SEQ}, "
                "message = '休市' WHERE run_id = ?",
                (self._now(), run_id),
            )
        return run_id

    def start(self, run_id: str, *, deadline: datetime | None = None) -> None:
        """進入 `running`、`attempt` 加一。`started_at` 保留第一次；`deadline` 只在原本沒有時設定。"""
        with self._transaction() as conn:
            conn.execute(
                f"UPDATE job_run SET state = 'running', attempt = attempt + 1, start_seq = {_NEXT_SEQ}, "
                "started_at = coalesce(started_at, ?), deadline_at = coalesce(deadline_at, ?), "
                "next_attempt_at = NULL WHERE run_id = ?",
                (self._now(), _stamp(deadline), run_id),
            )

    def finish(
        self,
        run_id: str,
        state: str,
        *,
        error_type: str | None = None,
        rows: int | None = None,
        message: str | None = None,
        interrupted: bool = False,
    ) -> None:
        with self._transaction() as conn:
            conn.execute(
                f"UPDATE job_run SET state = ?, finished_at = ?, finish_seq = {_NEXT_SEQ}, error_type = ?, "
                "rows = ?, message = ?, interrupted = ?, next_attempt_at = NULL WHERE run_id = ?",
                (state, self._now(), error_type, rows, message, int(interrupted), run_id),
            )

    def reopen_as_catch_up(self, run_id: str) -> None:
        """停機期間已過截止的排隊列：改當補跑，截止從下一次執行起算。"""
        with self._transaction() as conn:
            conn.execute(
                "UPDATE job_run SET trigger_kind = 'catch_up', deadline_at = NULL WHERE run_id = ?", (run_id,)
            )

    def retry_later(
        self, run_id: str, next_at: datetime, *, error_type: str, message: str, throttled: bool = False
    ) -> None:
        with self._transaction() as conn:
            conn.execute(
                "UPDATE job_run SET state = 'retry_wait', next_attempt_at = ?, error_type = ?, message = ?, "
                "throttled = throttled + ? WHERE run_id = ?",
                (_stamp(next_at), error_type, message, int(throttled), run_id),
            )

    # ---------------------------------------------------------------- 排程查詢

    def get(self, run_id: str) -> JobRun | None:
        runs = self._runs("run_id = ?", (run_id,))
        return runs[0] if runs else None

    def slot_rows(self, job: str, trade_date: date) -> list[JobRun]:
        return self._runs("job = ? AND trade_date = ?", (job, trade_date.isoformat()))

    def waiting(self) -> list[JobRun]:
        return self._runs("state IN ('scheduled', 'retry_wait')")

    def running(self) -> list[JobRun]:
        return self._runs("state = 'running'")

    def is_empty(self) -> bool:
        return not self._query("SELECT 1 FROM job_run LIMIT 1")

    def has_catch_up_queued(self) -> bool:
        """是否還有排隊中或執行中的補跑（等重試的不算）。"""
        return bool(
            self._query(
                "SELECT 1 FROM job_run WHERE trigger_kind = 'catch_up' AND state IN ('scheduled', 'running') LIMIT 1"
            )
        )

    def uncovered_successes(self, job: str, upstreams: tuple[str, ...]) -> list[JobRun]:
        """`job` 還沒涵蓋到的上游成功紀錄。

        `job` 有等待或執行中的列，或在上游成功之後開始過（中斷的不算），就算涵蓋。
        """
        pending = f"SELECT 1 FROM job_run WHERE job = ? AND state IN ({_marks(PENDING_STATES)}) LIMIT 1"
        if not upstreams or self._query(pending, (job, *PENDING_STATES)):
            return []
        covered = self._query(
            "SELECT coalesce(max(start_seq), 0) FROM job_run WHERE job = ? AND interrupted = 0", (job,)
        )[0][0]
        return self._runs(
            f"job IN ({_marks(upstreams)}) AND state = 'success' AND finish_seq > ?", (*upstreams, covered)
        )

    def interrupted_since(self, job: str, seq: int) -> int:
        return self._query(
            "SELECT count(*) FROM job_run WHERE job = ? AND interrupted = 1 AND start_seq > ?", (job, seq)
        )[0][0]

    def observed_holidays(self) -> set[date]:
        """價量工作回報停市（`HolidayError`）且之後沒有成功過的日期。"""
        rows = self._query(
            "SELECT DISTINCT trade_date FROM job_run AS h WHERE job IN ('prices', 'prices_final') "
            "AND state = 'skipped_holiday' AND error_type = 'holiday' AND NOT EXISTS "
            "(SELECT 1 FROM job_run AS s WHERE s.job = h.job AND s.trade_date = h.trade_date AND s.state = 'success')"
        )
        return {date.fromisoformat(r[0]) for r in rows}

    # ---------------------------------------------------------------- 維運狀態

    def get_state(self, key: str) -> str | None:
        rows = self._query("SELECT value FROM daemon_state WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def set_state(self, key: str, value: str) -> None:
        with self._transaction() as conn:
            conn.execute(
                "INSERT INTO daemon_state(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, value, self._now()),
            )

    def heartbeat_at(self) -> datetime | None:
        value = self.get_state("heartbeat")
        return None if value is None else datetime.fromisoformat(value)

    def add_rate_limit(self, job: str) -> None:
        now = now_taipei(self.clock)
        with self._transaction() as conn:
            conn.execute("DELETE FROM rate_limit WHERE at < ?", (isoformat_ms(now - timedelta(days=1)),))
            conn.execute("INSERT INTO rate_limit(job, at) VALUES (?, ?)", (job, isoformat_ms(now)))

    def rate_limited_since(self, since: datetime) -> dict[str, int]:
        rows = self._query("SELECT job, count(*) FROM rate_limit WHERE at >= ? GROUP BY job", (isoformat_ms(since),))
        return {r[0]: r[1] for r in rows}

    # ---------------------------------------------------------------- 手動重跑請求

    def add_rerun_request(self, job: str, trade_date: date, requested_at: datetime | None = None) -> int:
        with self._transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO rerun_request(job, trade_date, requested_at) VALUES (?, ?, ?)",
                (job, trade_date.isoformat(), _stamp(requested_at) or self._now()),
            )
            return cursor.lastrowid

    def pending_requests(self) -> list[dict]:
        return [dict(r) for r in self._query("SELECT * FROM rerun_request WHERE run_id IS NULL ORDER BY id")]

    def get_rerun_request(self, request_id: int) -> dict | None:
        rows = self._query("SELECT * FROM rerun_request WHERE id = ?", (request_id,))
        return dict(rows[0]) if rows else None

    def claim_request(self, request_id: int) -> str | None:
        """把待處理請求轉成一列 `manual` 執行紀錄，回傳 `run_id`；已被領走回 None。"""
        with self._transaction() as conn:
            row = conn.execute("SELECT * FROM rerun_request WHERE id = ?", (request_id,)).fetchone()
            if row is None or row["run_id"] is not None:
                return None
            run_id = self._insert(conn, row["job"], date.fromisoformat(row["trade_date"]), "manual")
            conn.execute("UPDATE rerun_request SET run_id = ? WHERE id = ?", (run_id, request_id))
        return run_id

    # ---------------------------------------------------------------- 對外查詢

    def list_runs(
        self,
        since: date | datetime | None = None,
        state: str | None = None,
        job: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        """新到舊；欄位即 `contracts/api/job_runs.schema.json` 的項目。`since` 比對開始（或建立）時間。"""
        where, params = ["1 = 1"], []
        if since is not None:
            where.append("coalesce(started_at, created_at) >= ?")
            params.append(isoformat_ms(since) if isinstance(since, datetime) else since.isoformat())
        for column, value in (("state", state), ("job", job)):
            if value is not None:
                where.append(f"{column} = ?")
                params.append(value)
        rows = self._query(
            f"SELECT * FROM job_run WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
            (*params, -1 if limit is None else limit),
        )
        return [
            {
                "run_id": r["run_id"],
                "job": r["job"],
                "trade_date": r["trade_date"],
                "state": r["state"],
                "attempt": max(r["attempt"], 1),
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
                "error_type": r["error_type"],
                "rows": r["rows"],
                "message": r["message"],
                "trigger": r["trigger_kind"],
            }
            for r in rows
        ]

    def job_statuses(self, jobs: Mapping[str, JobSpec]) -> list[JobStatus]:
        """各工作的現況。最近一次「成功或失敗」是失敗時一律回 `failed`（直到再次成功才解除）。

        負責逐日資料的工作（`owns_dates`）另看每個交易日：某天失敗後，隔天成功不算補上，
        要到那一天重跑成功才解除，否則正本中間缺一天、燈號卻是綠的。
        例外：那一天之後確認是休市（`skipped_holiday`），本來就不會有資料，失敗一併解除。
        """
        return [self._job_status(name, spec.owns_dates) for name, spec in jobs.items()]

    def _oldest_gap(self, job: str) -> JobRun | None:
        """近 `GAP_WINDOW` 內，最後一次「成功或失敗」是失敗的最舊交易日。"""
        since = (now_taipei(self.clock).date() - GAP_WINDOW).isoformat()
        gaps = self._runs(
            "job = ? AND trade_date >= ? AND state = 'failed' AND NOT EXISTS (SELECT 1 FROM job_run AS later "
            "WHERE later.job = job_run.job AND later.trade_date = job_run.trade_date "
            "AND later.state IN ('success', 'failed') AND later.finish_seq > job_run.finish_seq) "
            f"AND NOT {_CONFIRMED_CLOSED}",
            (job, since),
            "trade_date LIMIT 1",
        )
        return gaps[0] if gaps else None

    def _job_status(self, job: str, owns_dates: bool) -> JobStatus:
        latest = self._runs("job = ?", (job,), "id DESC LIMIT 1")
        if not latest:
            return JobStatus(job=job, last_state=None)
        decisive = self._runs(
            f"job = ? AND (state = 'success' OR (state = 'failed' AND NOT {_CONFIRMED_CLOSED}))",
            (job,),
            "finish_seq DESC LIMIT 1",
        )
        shown = decisive[0] if decisive and decisive[0].state == "failed" else latest[0]
        if owns_dates and shown.state != "failed":
            shown = self._oldest_gap(job) or shown
        times = dict(
            (r[0], datetime.fromisoformat(r[1]))
            for r in self._query(
                "SELECT state, max(finished_at) FROM job_run WHERE job = ? AND state IN ('success', 'failed') "
                "GROUP BY state",
                (job,),
            )
        )
        return JobStatus(job, shown.state, shown.run_id, times.get("success"), times.get("failed"))


def list_runs(
    settings: Settings,
    *,
    since: date | datetime | None = None,
    state: str | None = None,
    job: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    store = RunStore.from_settings(settings, readonly=True)
    try:
        return store.list_runs(since, state, job, limit)
    finally:
        store.close()


def job_statuses(settings: Settings) -> list[JobStatus]:
    """契約工作表裡每個工作一筆。"""
    store = RunStore.from_settings(settings, readonly=True)
    try:
        return store.job_statuses(load_jobs(settings.contracts_dir))
    finally:
        store.close()
