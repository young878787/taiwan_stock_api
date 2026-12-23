"""排程決策：哪些（工作 × 日期）該建立、派工順序、連鎖與補跑。狀態全部落在 `RunStore`，本身可隨時重建。

- 每次 `plan` 從游標掃到今天：主機休眠或跨午夜漏掉的觸發點會補上，與啟動補跑是同一套邏輯。
- 補跑起點（`catchup_floor`）在首次啟動時決定：`daily` 最後日期，空表則今天；之後只往前看 `catchup_days` 天。
- 列已存在就不再建立；只有啟動時（`startup`）會替「中斷或暫時性錯誤而失敗」的日期另建新列。
- `maintenance`（`every_day`）錯過不補；`weekly`、`next_trading_day` 只看最近一次。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from kstock.daemon.calendar_view import CalendarView, latest_date
from kstock.daemon.jobspec import JobSpec
from kstock.daemon.runstore import PENDING_STATES, JobRun, RunStore
from kstock.obs import TAIPEI, ErrorType, get_logger, log_event

CATCHUP_DAYS = 30
CATCH_UP_WINDOW = timedelta(minutes=60)  # 已過截止的補跑：第一次執行起算
MAX_INTERRUPTS = 3  # 同一日期連續把行程拖垮幾次就不再自動重跑
TRANSIENT_ERRORS = frozenset({ErrorType.NETWORK, ErrorType.RATE_LIMITED, ErrorType.UPSTREAM_NOT_READY})
_FLOOR_KEY = "catchup_floor"
_LOG = get_logger("scheduler", "plan")


def combine(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=TAIPEI)


def latest_weekday(spec: JobSpec, now: datetime) -> date:
    """`weekly` 工作最近一個已到觸發時間的日期。"""
    today = now.date()
    day = today - timedelta(days=(today.weekday() - spec.weekday) % 7)
    return day - timedelta(days=7) if combine(day, spec.at) > now else day


class Scheduler:
    def __init__(
        self,
        jobs: dict[str, JobSpec],
        runs: RunStore,
        calendar: CalendarView,
        *,
        catchup_days: int = CATCHUP_DAYS,
    ) -> None:
        self.jobs = jobs
        self.runs = runs
        self.calendar = calendar
        self.catchup_days = catchup_days
        self._cursor: date | None = None
        self._floor: date | None = None

    # ---------------------------------------------------------------- 啟動

    def startup(self, now: datetime) -> None:
        """只能在持有 collector 鎖時呼叫：殘留的 `running` 一定是上一個行程留下的。"""
        for run in self.runs.running():
            self.runs.finish(
                run.run_id, "failed", error_type=ErrorType.BUG, message="daemon 重啟時中斷", interrupted=True
            )
            log_event(
                _LOG, "ERROR", "job_interrupted", "daemon 重啟時中斷",
                job=run.job, run_id=run.run_id, trade_date=run.trade_date, error_type=ErrorType.BUG,
            )
        for run in self.runs.waiting():
            if run.job not in self.jobs:
                self.runs.finish(run.run_id, "failed", error_type=ErrorType.BUG, message="工作已自 jobs.json 移除")
            elif run.deadline_at is not None and run.deadline_at <= now:
                self.runs.reopen_as_catch_up(run.run_id)
        self._floor = self._load_floor(now.date())
        self._cursor = None
        self.plan(now, startup=True)

    def _load_floor(self, today: date) -> date:
        stored = self.runs.get_state(_FLOOR_KEY)
        if stored:
            return date.fromisoformat(stored)
        last = latest_date(self.calendar.store, "daily")
        floor = min(last or today, today)
        self.runs.set_state(_FLOOR_KEY, floor.isoformat())
        reason = "daily 最後日期" if last else "daily 沒有資料，只從今天開始"
        log_event(_LOG, "INFO", "catchup_floor_set", f"首次啟動，補跑起點 {floor}（{reason}）")
        return floor

    # ---------------------------------------------------------------- 建立執行紀錄

    def plan(self, now: datetime, *, startup: bool = False) -> None:
        today = now.date()
        earliest = max(self._floor, today - timedelta(days=self.catchup_days))
        day = max(earliest, self._cursor) if self._cursor else earliest
        while day <= today:
            for spec in self.jobs.values():
                if spec.trigger == "daily":
                    self._plan_daily(spec, day, now, startup)
            day += timedelta(days=1)
        self._cursor = today
        for spec in self.jobs.values():
            if spec.trigger == "weekly":
                self._plan_weekly(spec, now, earliest, startup)
            elif spec.trigger == "next_trading_day":
                self._plan_next_trading_day(spec, now, earliest, startup)
        self.plan_chains(now)

    def _plan_daily(self, spec: JobSpec, day: date, now: datetime, startup: bool) -> None:
        due, deadline = combine(day, spec.at), combine(day, spec.deadline_at)
        every_day = spec.calendar == "every_day"
        if now < due or (every_day and (day != now.date() or now >= deadline)):
            return
        rows = self._slot(spec.name, day, due)
        if not self._needs_run(rows, startup):
            return
        if not every_day and not self.calendar.is_trading_day(day):
            if day == now.date():
                self.runs.add_skipped(spec.name, day)
                log_event(_LOG, "INFO", "job_skipped_holiday", "休市", job=spec.name, trade_date=day)
            return
        self._create(spec, day, now, due, deadline, again=bool(rows), late_day=day < now.date())

    def _plan_weekly(self, spec: JobSpec, now: datetime, earliest: date, startup: bool) -> None:
        day = latest_weekday(spec, now)
        if day < earliest:
            return
        due = combine(day, spec.at)
        rows = self._slot(spec.name, day, due)
        if self._needs_run(rows, startup):
            self._create(spec, day, now, due, combine(day, spec.deadline_at), again=bool(rows), late_day=False)

    def _plan_next_trading_day(self, spec: JobSpec, now: datetime, earliest: date, startup: bool) -> None:
        run_day, day = self.next_day_occurrence(spec, now)
        if day is None or day < earliest:
            return
        due = combine(run_day, spec.at)
        rows = self._slot(spec.name, day, due)
        if self._needs_run(rows, startup):
            deadline = combine(run_day, spec.deadline_at)
            self._create(spec, day, now, due, deadline, again=bool(rows), late_day=run_day < now.date())

    def next_day_occurrence(self, spec: JobSpec, now: datetime) -> tuple[date | None, date | None]:
        """(最近一次該執行的日子, 它要處理的前一交易日)。"""
        run_day = self.calendar.last_trading_day(now.date())
        if run_day is not None and combine(run_day, spec.at) > now:
            run_day = self.calendar.previous_trading_day(run_day)
        if run_day is None:
            return None, None
        day = self.calendar.previous_trading_day(run_day)
        closed = self.runs.observed_holidays()
        while day in closed:
            day = self.calendar.previous_trading_day(day)
        return run_day, day

    def default_trade_date(self, spec: JobSpec, now: datetime) -> date | None:
        """手動重跑沒給日期時：最近一次已到觸發時間的那個日期。"""
        if spec.trigger == "weekly":
            return latest_weekday(spec, now)
        if spec.trigger == "next_trading_day":
            return self.next_day_occurrence(spec, now)[1]
        day = self.calendar.last_trading_day(now.date())
        if spec.trigger == "daily":
            if spec.calendar == "every_day":
                day = now.date()
            if day is not None and combine(day, spec.at) > now:
                day = self.calendar.previous_trading_day(day)
        return day

    def _slot(self, job: str, day: date, due: datetime) -> list[JobRun]:
        """該日期既有的紀錄；手動執行只有在觸發時間之後成功才算數。"""
        return [
            r
            for r in self.runs.slot_rows(job, day)
            if r.trigger != "manual" or (r.state == "success" and r.finished_at >= due)
        ]

    @staticmethod
    def _needs_run(rows: list[JobRun], startup: bool) -> bool:
        if not rows:
            return True
        if not startup or any(r.state != "failed" for r in rows):
            return False
        if sum(r.interrupted for r in rows) >= MAX_INTERRUPTS:
            return False
        return rows[-1].interrupted or rows[-1].error_type in TRANSIENT_ERRORS

    def _create(
        self, spec: JobSpec, day: date, now: datetime, due: datetime, deadline: datetime, *, again: bool, late_day: bool
    ) -> None:
        late = now >= deadline
        trigger = "catch_up" if late or late_day or again else "schedule"
        run_id = self.runs.add(spec.name, day, trigger, due=due, deadline=None if late else deadline)
        log_event(
            _LOG, "INFO", "job_scheduled", f"排定（{trigger}）", job=spec.name, run_id=run_id, trade_date=day
        )

    # ---------------------------------------------------------------- 連鎖

    def plan_chains(self, now: datetime) -> None:
        """上游有尚未涵蓋的成功就排下游；全部來自補跑時，等補跑排完只跑一次。"""
        for spec in self.jobs.values():
            fresh = self.runs.uncovered_successes(spec.name, spec.upstreams)
            if not fresh:
                continue
            if all(r.trigger == "catch_up" for r in fresh) and self.runs.has_catch_up_queued():
                continue
            # 從最新的上游成功起算：有新資料就重新給機會
            if self.runs.interrupted_since(spec.name, max(r.finish_seq for r in fresh)) >= MAX_INTERRUPTS:
                continue
            self.add_chained(spec, max(r.trade_date for r in fresh), now)

    def add_chained(self, spec: JobSpec, day: date, now: datetime) -> str:
        minutes = spec.deadline_after_min
        deadline = None if minutes is None else now + timedelta(minutes=minutes)
        run_id = self.runs.add(spec.name, day, "chained", due=now, deadline=deadline)
        log_event(_LOG, "INFO", "job_scheduled", "排定（chained）", job=spec.name, run_id=run_id, trade_date=day)
        return run_id

    # ---------------------------------------------------------------- 派工

    def ready(self, now: datetime) -> list[JobRun]:
        """到時間的列：手動 → 連鎖 → 其他依（觸發時刻）由舊到新。"""
        rank = {"manual": 0, "chained": 1}
        due = [r for r in self.runs.waiting() if r.state == "scheduled" or r.next_attempt_at <= now]
        return sorted(due, key=lambda r: (rank.get(r.trigger, 2), r.due_at, r.id))

    def expired(self, now: datetime) -> list[JobRun]:
        """等重試中但已過截止的列。還沒執行過的不算：至少給一次機會。"""
        return [
            r
            for r in self.runs.waiting()
            if r.state == "retry_wait" and r.deadline_at is not None and r.deadline_at <= now
        ]

    def final_volume_step(self, run: JobRun, now: datetime) -> str:
        """`prices_final` 處理過去的日期時：`wait`（prices 還沒結束）、`done`（不必重抓）或 `run`。

        `prices` 在該日之後才成功，抓到的就是最終量（jobs.json notes 第 6 條）；
        當天成功的是暫值，仍要執行。
        """
        if run.job != "prices_final" or run.trigger == "manual" or run.trade_date >= now.date():
            return "run"
        prices = self.runs.slot_rows("prices", run.trade_date)
        if any(r.state in PENDING_STATES for r in prices):
            return "wait"
        final = any(r.state == "success" and r.finished_at.date() > run.trade_date for r in prices)
        return "done" if final else "run"
