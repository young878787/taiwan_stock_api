"""採集服務主體：asyncio 單執行緒迴圈，每一輪做一次 `step()`（設計文件 D10）。

`step()` 是同步的（收結果 → 收手動請求 → 排程 → 派工 → 心跳 → 健康檢查），測試以假時鐘直接呼叫；
工作本體在另一條執行緒。同一時間只跑一個會寫資料的工作。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import Future, wait
from datetime import datetime, timedelta

from kstock.adapters.official import OfficialClient
from kstock.config.settings import Settings
from kstock.daemon.calendar_view import CalendarView
from kstock.daemon.jobspec import load_jobs
from kstock.daemon.runstore import JobRun, RunStore
from kstock.daemon.scheduler import CATCH_UP_WINDOW, CATCHUP_DAYS, Scheduler
from kstock.daemon.sdnotify import Notifier
from kstock.daemon.status import build_snapshot
from kstock.daemon.worker import NON_WRITERS, QUARANTINE_RULE, Active, Settler, Task, start_thread
from kstock.ingest.job import JobContext, JobFunction
from kstock.ingest.lock import CollectorLock
from kstock.obs import Clock, get_logger, isoformat_ms, log_event, now_taipei, run_context
from kstock.obs.alerts import AlertStore, Sender, http_sender
from kstock.obs.health import HEALTH_RULES, evaluate, load_freshness_rules
from kstock.storage.market import MarketStore

HEARTBEAT_INTERVAL = timedelta(seconds=30)
HEALTH_INTERVAL = timedelta(seconds=60)
TICK_S = 5.0
STOP_TIMEOUT_S = 60
_LOG = get_logger("scheduler", "daemon")

Runner = Callable[[Callable[[], object]], Future]
Waiter = Callable[[float], Awaitable[None]]


class Service:
    def __init__(
        self,
        settings: Settings,
        registry: Mapping[str, JobFunction],
        *,
        clock: Clock = now_taipei,
        sleep: Callable[[float], None] = time.sleep,
        runner: Runner = start_thread,
        notifier: Notifier | None = None,
        official: OfficialClient | None = None,
        sender: Sender = http_sender,
        waiter: Waiter | None = None,
        catchup_days: int = CATCHUP_DAYS,
    ) -> None:
        self.settings = settings
        self.jobs = load_jobs(settings.contracts_dir)
        if missing := [name for name in self.jobs if name not in registry]:
            raise ValueError(f"工作表裡有沒註冊的工作：{', '.join(missing)}")
        self.registry = registry
        self.clock = clock
        self.sleep = sleep
        self.runner = runner
        self.notifier = notifier or Notifier("")
        self.official = official or OfficialClient(sleep=sleep)
        self.waiter = waiter or self._wait
        self.store = MarketStore(settings_=settings)
        self.runs = RunStore.from_settings(settings, clock=clock)
        self.alerts = AlertStore.from_settings(settings, clock=clock, sender=sender)
        self.scheduler = Scheduler(self.jobs, self.runs, CalendarView(self.store), catchup_days=catchup_days)
        self.settler = Settler(settings, self.runs, self.alerts, self.official)
        self.lock = CollectorLock(settings)
        self._active: list[Active] = []
        self._stuck: dict[str, Active] = {}  # 逾時但執行緒還沒結束
        self._beat_at: datetime | None = None
        self._health_at: datetime | None = None
        self._health_due = False
        self._unhealthy = False
        self._stopping = False
        self._wake: Callable[[], None] = lambda: None
        self._event: asyncio.Event | None = None

    def _now(self) -> datetime:
        return now_taipei(self.clock)

    @property
    def has_stuck_job(self) -> bool:
        """有逾時但執行緒還沒結束的工作；持鎖者這時不得放掉 collector 鎖。"""
        return any(not active.future.done() for active in self._stuck.values())

    # ---------------------------------------------------------------- 一輪

    def startup(self) -> None:
        """持有 collector 鎖之後呼叫一次：修復寫到一半的快取檔、回收中斷的紀錄並排定補跑。"""
        if repaired := self.store.recover():
            names = "、".join(map(str, repaired))
            log_event(_LOG, "WARNING", "market_cache_rebuilt", f"快取檔與資料庫不符，已由資料庫重建：{names}")
        self.scheduler.startup(self._now())

    def step(self) -> None:
        now = self._now()
        self._reap(now)
        if not self._stopping:
            self._take_requests()
            self.scheduler.plan(now)
            for run in self.scheduler.expired(now):
                self.settler.expire(run)
                self._health_due = True
            self._dispatch()
        now = self._now()
        self._beat(now)
        self._check_health(now)

    def _take_requests(self) -> None:
        for request in self.runs.pending_requests():
            run_id = self.runs.claim_request(request["id"])
            if request["job"] not in self.jobs:  # 領走並結案，免得每輪重看、CLI 一直等
                self.runs.finish(run_id, "failed", error_type="bug", message="未知的工作")
                log_event(_LOG, "WARNING", "rerun_rejected", f"未知的工作：{request['job']}")
                continue
            log_event(_LOG, "INFO", "rerun_accepted", "收到手動重跑", job=request["job"], run_id=run_id)

    # ---------------------------------------------------------------- 派工

    def _dispatch(self) -> None:
        while self._start_next():
            self._reap(self._now())

    def _start_next(self) -> bool:
        """派出第一個可以跑的工作；沒有就回 False。"""
        now = self._now()
        busy = {a.run.job for a in self._active} | set(self._stuck)
        writer_busy = any(name not in NON_WRITERS for name in busy)
        for run in self.scheduler.ready(now):
            if run.job in busy or (writer_busy and run.job not in NON_WRITERS):
                continue
            step = self.scheduler.final_volume_step(run, now)
            if step == "wait":
                continue
            if step == "done":
                self.runs.start(run.run_id)
                self.runs.finish(run.run_id, "success", message="補跑：prices 已取最終值，不重抓")
                self.scheduler.plan_chains(now)
                return True
            self._active.append(self._launch(run, now))
            return True
        return False

    def _launch(self, run: JobRun, now: datetime) -> Active:
        spec = self.jobs[run.job]
        # 已過截止才補跑的列沒有 deadline：從第一次執行起算
        self.runs.start(run.run_id, deadline=now + CATCH_UP_WINDOW if run.trigger == "catch_up" else None)
        run = self.runs.get(run.run_id)
        if run.job not in NON_WRITERS:  # 並行的非寫入工作不得清掉寫入工作的現場
            self.official.last = None
        context = JobContext(
            trade_date=run.trade_date,
            run_id=run.run_id,
            settings=self.settings,
            store=self.store,
            official=self.official,
            clock=self.clock,
            sleep=self.sleep,
        )
        with run_context(job=run.job, run_id=run.run_id, trade_date=run.trade_date):
            log_event(_LOG, "INFO", "job_started", f"開始（第 {run.attempt} 次，{run.trigger}）")
            future = self.runner(Task(run.job, self.registry[run.job], context))
        future.add_done_callback(lambda _: self._wake())
        return Active(run, spec, future, now)

    # ---------------------------------------------------------------- 收結果

    def _reap(self, now: datetime) -> None:
        for active in list(self._active):
            if active.future.done():
                self._active.remove(active)
                self._settle(active, now)
            elif active.timed_out(now) and not self._stopping:
                self._active.remove(active)
                self._stuck[active.run.job] = Active(active.run, active.spec, active.future, now)
                with self._context(active.run):
                    self.settler.abandon(active.run, f"逾時 {active.spec.timeout_min} 分鐘，執行緒仍在跑")
                self._health_due = True
        for job, stuck in list(self._stuck.items()):
            if stuck.future.done():
                del self._stuck[job]
                self._late_finish(stuck, now)

    @staticmethod
    def _context(run: JobRun):
        return run_context(job=run.job, run_id=run.run_id, trade_date=run.trade_date)

    def _record(self, active: Active, now: datetime) -> str:
        """把已結束的執行寫回紀錄，回傳新狀態。"""
        with self._context(active.run):
            exc = active.future.exception()
            if exc is None:
                return self.settler.success(active.run, active.future.result(), active.started, now)
            return self.settler.failure(active.run, active.spec, exc, now)

    def _settle(self, active: Active, now: datetime) -> None:
        if self._record(active, now) in ("failed", "quarantined"):
            self._health_due = True
        self.scheduler.plan_chains(now)

    def _late_finish(self, stuck: Active, now: datetime) -> None:
        """逾時的工作終於結束：紀錄維持 failed；若其實成功了，下游仍要重建。"""
        exc = stuck.future.exception()
        with self._context(stuck.run):
            outcome = "成功" if exc is None else f"{type(exc).__name__}"
            log_event(_LOG, "WARNING", "job_late_finish", f"逾時的工作結束（{outcome}）")
        if exc is None:
            for child in stuck.spec.downstream:
                self.scheduler.add_chained(self.jobs[child], stuck.run.trade_date, now)

    # ---------------------------------------------------------------- 心跳與健康

    def healthy(self, now: datetime) -> bool:
        """卡住的執行緒超過寬限（再一個 timeout）仍不結束就停止餵狗，讓 systemd 重啟。"""
        return all(not stuck.timed_out(now) for stuck in self._stuck.values())

    def _beat(self, now: datetime) -> None:
        if self._beat_at is not None and now - self._beat_at < HEARTBEAT_INTERVAL:
            return
        if not self.healthy(now):
            if not self._unhealthy:
                self._unhealthy = True
                jobs = "、".join(self._stuck)
                log_event(_LOG, "ERROR", "watchdog_withheld", f"工作卡住（{jobs}），停止心跳等待重啟")
            return
        self._unhealthy = False
        self._beat_at = now
        self.runs.set_state("heartbeat", isoformat_ms(now))
        self.notifier.watchdog()

    def _check_health(self, now: datetime) -> None:
        due = self._health_at is None or now - self._health_at >= HEALTH_INTERVAL
        if not (due or self._health_due):
            return
        self._health_at, self._health_due = now, False
        try:
            rules = load_freshness_rules(self.settings.contracts_dir)
            report = evaluate(build_snapshot(self.settings, now), rules)
            self.alerts.reconcile(report.reasons, HEALTH_RULES)
        except Exception as exc:  # 監控故障不得拖垮採集
            log_event(_LOG, "ERROR", "health_check_failed", f"{type(exc).__name__}: {exc}", exc_info=exc)

    # ---------------------------------------------------------------- 手動直接執行

    def run_manual(self, run_id: str) -> str:
        """daemon 沒在跑時由 CLI 使用（呼叫端持有鎖）：執行這一列與它引發的下游，回傳最終狀態。"""
        run = self.runs.get(run_id)
        active = self._launch(run, self._now())
        done, _ = wait([active.future], timeout=active.spec.timeout_min * 60)
        now = self._now()
        if not done:
            self._stuck[run.job] = active
            with self._context(active.run):
                self.settler.abandon(active.run, f"逾時 {active.spec.timeout_min} 分鐘")
            return "failed"
        state = self._record(active, now)
        if state == "success":
            self.alerts.resolve("job_failed", run.job)
            self.alerts.resolve(QUARANTINE_RULE, run.job)
            for child in active.spec.downstream:
                self.run_manual(self.scheduler.add_chained(self.jobs[child], run.trade_date, now))
        return state

    # ---------------------------------------------------------------- 主迴圈與停機

    def request_stop(self) -> None:
        self._stopping = True
        self._wake()

    async def _wait(self, timeout: float) -> None:
        """睡到逾時，或工作結束／收到停止要求。"""
        try:
            await asyncio.wait_for(self._event.wait(), timeout)
        except TimeoutError:
            return
        finally:
            self._event.clear()

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        self._event = asyncio.Event()
        self._wake = lambda: loop.is_closed() or loop.call_soon_threadsafe(self._event.set)
        self.notifier.ready()  # 等鎖也算啟動完成，避免被 systemd 當成啟動逾時
        try:
            if await self._acquire_lock():
                self.startup()
                log_event(_LOG, "INFO", "daemon_started", "採集服務啟動")
                while not self._stopping:
                    self.step()
                    if not self._stopping:
                        await self.waiter(TICK_S)
            await self._shutdown()
        finally:
            self._wake = lambda: None

    async def _acquire_lock(self) -> bool:
        waiting = False
        while not self._stopping:
            if self.lock.acquire():
                if waiting:
                    log_event(_LOG, "INFO", "lock_acquired", "已取得 collector 鎖")
                return True
            if not waiting:
                waiting = True
                log_event(_LOG, "WARNING", "lock_waiting", "collector 鎖被占用，等待中")
                self.notifier.status("等待 collector 鎖")
            now = self._now()
            self._beat(now)
            self._check_health(now)  # 持鎖的可能是長時間回補：燈號照常判、照常告警
            await self.waiter(1.0)
        return False

    async def _shutdown(self) -> None:
        self.notifier.stopping()
        log_event(_LOG, "INFO", "daemon_stopping", "收到停止要求")
        deadline = self._now() + timedelta(seconds=STOP_TIMEOUT_S)
        while self._active and self._now() < deadline:
            self._reap(self._now())
            if self._active:
                await self.waiter(1.0)
                self._reap(self._now())
        for active in self._active:
            with self._context(active.run):
                self.settler.abandon(active.run, f"停機等待超過 {STOP_TIMEOUT_S} 秒，中止")
        abandoned = bool(self._active) or any(not s.future.done() for s in self._stuck.values())
        # 還有執行緒可能在寫：鎖留到行程結束由核心釋放
        if not abandoned:
            self.lock.release()
        self._active.clear()
        self.runs.close()
        log_event(_LOG, "INFO", "daemon_stopped", "採集服務結束")
