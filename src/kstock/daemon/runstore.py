"""`ops` schema 的 `job_run` 與維運狀態（`alert` 表屬 `kstock.obs.alerts`）。

一列代表一次排定的執行（`run_id` 不變，重試只累加 `attempt`），狀態機：
`scheduled → running → success｜retry_wait → running｜failed｜quarantined｜skipped_holiday`。

API 與 `kstock.ops` 用模組層的查詢函式 `list_runs`／`job_statuses`。
寫入端只有持有 collector 鎖的程序，唯一例外是 `add_rerun_request`。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from kstock.config.settings import Settings
from kstock.daemon.jobspec import JobSpec, load_jobs
from kstock.db import Database, open_database
from kstock.obs import Clock, isoformat_ms, new_run_id, now_taipei
from kstock.obs.health import JobStatus

GAP_WINDOW = timedelta(days=30)  # 與補跑範圍相同：更早的缺口由覆蓋率報告負責
PENDING_STATES = ("scheduled", "running", "retry_wait")
# 失敗列之後同一工作、同一日期確認是休市（臨時停市改日曆後重跑），這筆失敗就不再算數
_CONFIRMED_CLOSED = (
    "EXISTS (SELECT 1 FROM ops.job_run AS closed WHERE closed.job = job_run.job AND closed.trade_date = job_run.trade_date "
    "AND closed.state = 'skipped_holiday' AND closed.finish_seq > job_run.finish_seq)"
)
DONE_STATES = ("success", "skipped_holiday", "failed", "quarantined")
_NEXT_SEQ = "nextval('ops.job_event_seq')"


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
    def from_row(cls, row: Mapping[str, Any]) -> JobRun:
        return cls(**{name: row["trigger_kind" if name == "trigger" else name] for name in cls.__dataclass_fields__})


def _stamp(value: datetime | None) -> str | None:
    return None if value is None else isoformat_ms(value)


class RunStore:
    def __init__(self, settings: Settings, *, clock: Clock | None = None) -> None:
        self._settings = settings
        self.clock = clock

    @property
    def _database(self) -> Database:
        return open_database(self._settings)

    def _now(self) -> datetime:
        return now_taipei(self.clock)

    def _query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._database.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def _execute(self, sql: str, params: tuple) -> None:
        with self._database.connection() as conn:
            conn.execute(sql, params)

    def _runs(self, where: str, params: tuple = (), order: str = "id") -> list[JobRun]:
        rows = self._query(f"SELECT * FROM ops.job_run WHERE {where} ORDER BY {order}", params)
        return [JobRun.from_row(row) for row in rows]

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
        with self._database.transaction() as conn:
            return self._insert(conn, job, trade_date, trigger, due, deadline)

    def _insert(self, conn, job, trade_date, trigger, due=None, deadline=None) -> str:
        now = now_taipei(self.clock)
        run_id = new_run_id(job, now)
        conn.execute(
            "INSERT INTO ops.job_run(run_id, job, trade_date, state, trigger_kind, due_at, deadline_at, created_at) "
            "VALUES (%s, %s, %s, 'scheduled', %s, %s, %s, %s)",
            (run_id, job, trade_date, trigger, due or now, deadline, now),
        )
        return run_id

    def add_skipped(self, job: str, trade_date: date, trigger: str = "schedule") -> str:
        """日曆顯示休市：不執行，直接記 `skipped_holiday`（`error_type` 留空，與工作回報的停市區分）。"""
        with self._database.transaction() as conn:
            run_id = self._insert(conn, job, trade_date, trigger)
            conn.execute(
                f"UPDATE ops.job_run SET state = 'skipped_holiday', finished_at = %s, finish_seq = {_NEXT_SEQ}, "
                "message = '休市' WHERE run_id = %s",
                (self._now(), run_id),
            )
        return run_id

    def start(self, run_id: str, *, deadline: datetime | None = None) -> None:
        """進入 `running`、`attempt` 加一。`started_at` 保留第一次；`deadline` 只在原本沒有時設定。"""
        with self._database.connection() as conn:
            conn.execute(
                f"UPDATE ops.job_run SET state = 'running', attempt = attempt + 1, start_seq = {_NEXT_SEQ}, "
                "started_at = coalesce(started_at, %s), deadline_at = coalesce(deadline_at, %s), "
                "next_attempt_at = NULL WHERE run_id = %s",
                (self._now(), deadline, run_id),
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
        with self._database.connection() as conn:
            conn.execute(
                f"UPDATE ops.job_run SET state = %s, finished_at = %s, finish_seq = {_NEXT_SEQ}, error_type = %s, "
                "rows = %s, message = %s, interrupted = %s, next_attempt_at = NULL WHERE run_id = %s",
                (state, self._now(), error_type, rows, message, interrupted, run_id),
            )

    def reopen_as_catch_up(self, run_id: str) -> None:
        """停機期間已過截止的排隊列：改當補跑，截止從下一次執行起算。"""
        with self._database.connection() as conn:
            conn.execute(
                "UPDATE ops.job_run SET trigger_kind = 'catch_up', deadline_at = NULL WHERE run_id = %s", (run_id,)
            )

    def retry_later(
        self, run_id: str, next_at: datetime, *, error_type: str, message: str, throttled: bool = False
    ) -> None:
        with self._database.connection() as conn:
            conn.execute(
                "UPDATE ops.job_run SET state = 'retry_wait', next_attempt_at = %s, error_type = %s, message = %s, "
                "throttled = throttled + %s WHERE run_id = %s",
                (next_at, error_type, message, int(throttled), run_id),
            )

    # ---------------------------------------------------------------- 排程查詢

    def get(self, run_id: str) -> JobRun | None:
        runs = self._runs("run_id = %s", (run_id,))
        return runs[0] if runs else None

    def slot_rows(self, job: str, trade_date: date) -> list[JobRun]:
        return self._runs("job = %s AND trade_date = %s", (job, trade_date))

    def waiting(self) -> list[JobRun]:
        return self._runs("state IN ('scheduled', 'retry_wait')")

    def running(self) -> list[JobRun]:
        return self._runs("state = 'running'")

    def is_empty(self) -> bool:
        return not self._query("SELECT 1 FROM ops.job_run LIMIT 1")

    def has_catch_up_queued(self) -> bool:
        """是否還有排隊中或執行中的補跑（等重試的不算）。"""
        return bool(
            self._query(
                "SELECT 1 FROM ops.job_run WHERE trigger_kind = 'catch_up' AND state IN ('scheduled', 'running') LIMIT 1"
            )
        )

    def uncovered_successes(self, job: str, upstreams: tuple[str, ...]) -> list[JobRun]:
        """`job` 還沒涵蓋到的上游成功紀錄。

        `job` 有等待或執行中的列，或在上游成功之後開始過（中斷的不算），就算涵蓋。
        """
        pending = "SELECT 1 FROM ops.job_run WHERE job = %s AND state = ANY(%s) LIMIT 1"
        if not upstreams or self._query(pending, (job, list(PENDING_STATES))):
            return []
        covered = self._query(
            "SELECT coalesce(max(start_seq), 0) AS seq FROM ops.job_run WHERE job = %s AND NOT interrupted", (job,)
        )[0]["seq"]
        return self._runs(
            "job = ANY(%s) AND state = 'success' AND finish_seq > %s", (list(upstreams), covered)
        )

    def interrupted_since(self, job: str, seq: int) -> int:
        return self._query(
            "SELECT count(*) AS n FROM ops.job_run WHERE job = %s AND interrupted AND start_seq > %s", (job, seq)
        )[0]["n"]

    def observed_holidays(self) -> set[date]:
        """價量工作回報停市（`HolidayError`）且之後沒有成功過的日期。"""
        rows = self._query(
            "SELECT DISTINCT trade_date FROM ops.job_run AS h WHERE job IN ('prices', 'prices_final') "
            "AND state = 'skipped_holiday' AND error_type = 'holiday' AND NOT EXISTS "
            "(SELECT 1 FROM ops.job_run AS s WHERE s.job = h.job AND s.trade_date = h.trade_date AND s.state = 'success')"
        )
        return {row["trade_date"] for row in rows}

    # ---------------------------------------------------------------- 維運狀態

    def get_state(self, key: str) -> str | None:
        rows = self._query("SELECT value FROM ops.daemon_state WHERE key = %s", (key,))
        return rows[0]["value"] if rows else None

    def set_state(self, key: str, value: str) -> None:
        with self._database.connection() as conn:
            conn.execute(
                "INSERT INTO ops.daemon_state(key, value, updated_at) VALUES (%s, %s, %s) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                (key, value, self._now()),
            )

    def heartbeat_at(self) -> datetime | None:
        value = self.get_state("heartbeat")
        return None if value is None else datetime.fromisoformat(value)

    def add_rate_limit(self, job: str) -> None:
        now = now_taipei(self.clock)
        with self._database.connection() as conn:
            conn.execute("DELETE FROM ops.rate_limit WHERE at < %s", (now - timedelta(days=1),))
            conn.execute("INSERT INTO ops.rate_limit(job, at) VALUES (%s, %s)", (job, now))

    def rate_limited_since(self, since: datetime) -> dict[str, int]:
        rows = self._query("SELECT job, count(*) AS n FROM ops.rate_limit WHERE at >= %s GROUP BY job", (since,))
        return {row["job"]: row["n"] for row in rows}

    # ---------------------------------------------------------------- 手動重跑請求

    def add_rerun_request(self, job: str, trade_date: date, requested_at: datetime | None = None) -> int:
        rows = self._query(
            "INSERT INTO ops.rerun_request(job, trade_date, requested_at) VALUES (%s, %s, %s) RETURNING id",
            (job, trade_date, requested_at or self._now()),
        )
        return rows[0]["id"]

    def pending_requests(self) -> list[dict]:
        return self._query("SELECT * FROM ops.rerun_request WHERE run_id IS NULL ORDER BY id")

    def get_rerun_request(self, request_id: int) -> dict | None:
        rows = self._query("SELECT * FROM ops.rerun_request WHERE id = %s", (request_id,))
        return rows[0] if rows else None

    def claim_request(self, request_id: int) -> str | None:
        """把待處理請求轉成一列 `manual` 執行紀錄，回傳 `run_id`；已被領走回 None。"""
        with self._database.transaction() as conn:
            row = conn.execute("SELECT * FROM ops.rerun_request WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
            if row is None or row["run_id"] is not None:
                return None
            run_id = self._insert(conn, row["job"], row["trade_date"], "manual")
            conn.execute("UPDATE ops.rerun_request SET run_id = %s WHERE id = %s", (run_id, request_id))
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
            where.append("coalesce(started_at, created_at) >= %s")
            params.append(since)  # 日期＝當天台北 00:00 起（連線時區固定 Asia/Taipei）
        for column, value in (("state", state), ("job", job)):
            if value is not None:
                where.append(f"{column} = %s")
                params.append(value)
        rows = self._query(
            f"SELECT * FROM ops.job_run WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT %s",
            (*params, limit),
        )
        return [
            {
                "run_id": r["run_id"],
                "job": r["job"],
                "trade_date": r["trade_date"].isoformat(),
                "state": r["state"],
                "attempt": max(r["attempt"], 1),
                "started_at": _stamp(r["started_at"]),
                "finished_at": _stamp(r["finished_at"]),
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
        since = self._now().date() - GAP_WINDOW
        gaps = self._runs(
            "job = %s AND trade_date >= %s AND state = 'failed' AND NOT EXISTS (SELECT 1 FROM ops.job_run AS later "
            "WHERE later.job = job_run.job AND later.trade_date = job_run.trade_date "
            "AND later.state IN ('success', 'failed') AND later.finish_seq > job_run.finish_seq) "
            f"AND NOT {_CONFIRMED_CLOSED}",
            (job, since),
            "trade_date LIMIT 1",
        )
        return gaps[0] if gaps else None

    def _job_status(self, job: str, owns_dates: bool) -> JobStatus:
        latest = self._runs("job = %s", (job,), "id DESC LIMIT 1")
        if not latest:
            return JobStatus(job=job, last_state=None)
        decisive = self._runs(
            f"job = %s AND (state = 'success' OR (state = 'failed' AND NOT {_CONFIRMED_CLOSED}))",
            (job,),
            "finish_seq DESC LIMIT 1",
        )
        shown = decisive[0] if decisive and decisive[0].state == "failed" else latest[0]
        if owns_dates and shown.state != "failed":
            shown = self._oldest_gap(job) or shown
        rows = self._query(
            "SELECT state, max(finished_at) AS at FROM ops.job_run WHERE job = %s AND state IN ('success', 'failed') "
            "GROUP BY state",
            (job,),
        )
        times = {row["state"]: row["at"] for row in rows}
        return JobStatus(job, shown.state, shown.run_id, times.get("success"), times.get("failed"))


def list_runs(
    settings: Settings,
    *,
    since: date | datetime | None = None,
    state: str | None = None,
    job: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    return RunStore(settings).list_runs(since, state, job, limit)


def job_statuses(settings: Settings) -> list[JobStatus]:
    """契約工作表裡每個工作一筆。"""
    return RunStore(settings).job_statuses(load_jobs(settings.contracts_dir))
