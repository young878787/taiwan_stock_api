"""常駐迴圈：認領 → 在工作執行緒計算 → 主執行緒每秒回報進度，並處理取消、逾時與停止。

計算放在另一條執行緒，主執行緒才能在計算中途更新進度。取消與逾時在計算的檢查點生效；
逾時後仍停不下來就結束程序，由 systemd 重啟，不讓一件工作卡住整個佇列。
"""

from __future__ import annotations

import contextvars
import threading
import time
from collections.abc import Callable

from kstock.backtest.blocks.evaluate import StrategyError
from kstock.backtest.panel import PanelError
from kstock.backtest.sim import CostError
from kstock.backtest.worker.engine import Engine, Finished, Stopped
from kstock.config.settings import Settings
from kstock.db import DatabaseUnavailable
from kstock.obs import Clock, get_logger, log_event, now_taipei, run_context
from kstock.userstate.backtests.runs import ClaimedRun, RunQueue

IDLE_S = 0.5  # 沒有工作時多久看一次佇列
REPORT_S = 1.0  # 執行中多久寫一次進度、看一次有沒有要求取消
TIMEOUT_S = {"backtest": 180.0, "optimization": 3600.0}
GRACE_S = 60.0  # 要求停下之後，最多再等這麼久
_USER_ERRORS = (StrategyError, PanelError, CostError)
_log = get_logger("backtest", "worker")

INTERRUPTED = "回測服務在執行途中停止，請重新送出"
OUT_OF_MEMORY = "回測服務的記憶體超過上限而中斷：請縮小宇宙、縮短期間，或減少最佳化的組合數"


class Stuck(RuntimeError):
    """工作逾時後仍停不下來；只能結束程序。"""


class _Task:
    """一件工作的執行緒與它的進度。"""

    def __init__(self, engine: Engine, run: ClaimedRun) -> None:
        self.stop = threading.Event()
        self.progress: dict | None = None
        self.finished: Finished | None = None
        self.error: BaseException | None = None
        self._engine, self._run = engine, run
        # 執行緒不會沿用執行脈絡，日誌要帶 request_id 就得複製一份
        self.thread = threading.Thread(
            target=contextvars.copy_context().run, args=(self._work,), name="backtest", daemon=True
        )

    def _work(self) -> None:
        def progress(done: int, total: int, label: str) -> None:
            self.progress = {"done": done, "total": total, "label": label}

        try:
            self.finished = self._engine.execute(self._run.kind, self._run.spec, progress, self.stop)
        except BaseException as exc:  # 由主執行緒分類、記錄並寫回紀錄
            self.error = exc


class Worker:
    def __init__(
        self,
        settings: Settings,
        *,
        clock: Clock | None = None,
        engine: Engine | None = None,
        timeout_s: dict[str, float] | None = None,
        report_s: float = REPORT_S,
        grace_s: float = GRACE_S,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.queue = RunQueue(settings, clock or now_taipei)
        self.engine = engine or Engine(settings)
        self._timeouts, self._report_s, self._grace_s = timeout_s or TIMEOUT_S, report_s, grace_s
        self._monotonic = monotonic
        self._stopping = threading.Event()

    def request_stop(self, *_: object) -> None:
        self._stopping.set()

    def _since(self, started: float) -> float:
        return round((self._monotonic() - started) * 1000, 1)

    def warm_up(self) -> None:
        """先把面板讀進記憶體，第一件工作不必等；讀不到資料時留給工作本身回報。"""
        started = self._monotonic()
        try:
            panel = self.engine.evaluator().panel
        except PanelError as exc:
            log_event(_log, "WARNING", "panel_unavailable", str(exc))
            return
        log_event(
            _log, "INFO", "panel_loaded", f"資料面板 {panel.data_version}：{len(panel.symbols)} 檔", duration_ms=self._since(started)
        )

    def run_forever(self) -> None:
        self.queue.recover("interrupted", INTERRUPTED)
        self.warm_up()
        while not self._stopping.is_set():
            if not self.run_once():
                self._stopping.wait(IDLE_S)

    def run_once(self) -> bool:
        """認領並執行一件；沒有排隊中的工作時回 False。"""
        run = self.queue.claim()
        if run is None:
            return False
        with run_context(job="backtest", request_id=run.request_id):
            self._execute(run)
        return True

    def _execute(self, run: ClaimedRun) -> None:
        started = self._monotonic()
        limit = self._timeouts[run.kind]
        log_event(_log, "INFO", "run_started", f"開始 {run.kind}", job_id=run.job_id)
        task = _Task(self.engine, run)
        task.thread.start()
        why, stopped_at = None, 0.0
        while True:
            task.thread.join(self._report_s)
            if not task.thread.is_alive():
                break
            now = self._monotonic()
            cancelled = self.queue.report(run.job_id, task.progress)
            if why is None:
                why = "cancelled" if cancelled else "interrupted" if self._stopping.is_set() else None
                why = why or ("timeout" if now - started > limit else None)
                if why:
                    stopped_at = now
                    task.stop.set()
            elif now - stopped_at > self._grace_s:
                self._close(run, why, task, limit)
                raise Stuck(f"{run.kind} 工作 {run.job_id} 停不下來（{why}）")
        self._close(run, why, task, limit)
        log_event(_log, "INFO", "run_finished", f"結束 {run.kind}", job_id=run.job_id, duration_ms=self._since(started))

    def _close(self, run: ClaimedRun, why: str | None, task: _Task, limit: float) -> None:
        done = task.finished
        if done is not None and (not done.partial or why == "cancelled"):
            # 停下的要求來得太晚、已經算完的，照樣保存完整結果
            if run.kind == "optimization" and (holdout := done.result["periods"]["holdout"]):
                done.result["holdout_views"] = 1 + self.queue.earlier_holdouts(run, holdout)
            self.queue.finish(
                run.job_id,
                "cancelled" if done.partial else "done",
                result=done.result,
                summary=done.summary,
                trades=done.trades,
                data_version=done.data_version,
            )
        elif why == "cancelled":
            self.queue.finish(run.job_id, "cancelled")
        else:
            error = self._describe(run, why, task.error, limit)
            self.queue.finish(run.job_id, "failed", error=error)

    def _describe(self, run: ClaimedRun, why: str | None, exc: BaseException | None, limit: float) -> dict[str, str]:
        if why == "timeout":
            kind, message = "timeout", f"執行超過 {limit / 60:g} 分鐘，已中止：請縮小宇宙、縮短期間或減少組合數"
        elif why == "interrupted":
            kind, message = "interrupted", INTERRUPTED
        elif isinstance(exc, _USER_ERRORS):
            kind, message = "invalid_data", str(exc)
        elif isinstance(exc, MemoryError):
            kind, message = "out_of_memory", OUT_OF_MEMORY
        else:
            kind, message = "bug", f"內部錯誤（{type(exc).__name__}），請把工作編號提供給管理者"
        failed = kind in ("bug", "out_of_memory")
        detail = f"{type(exc).__name__}: {exc}" if exc is not None and not isinstance(exc, Stopped) else message
        log_event(
            _log,
            "ERROR" if failed else "WARNING",
            "run_failed",
            detail,
            job_id=run.job_id,
            reason=kind,
            error_type="bug" if failed else None,
            exc_info=exc if failed else None,
        )
        return {"error_type": kind, "message": message}


def recover_after(service_result: str, settings: Settings) -> int:
    """程序被強制結束後（systemd 的 ExecStopPost）立刻結案；`service_result` 是 `$SERVICE_RESULT`。"""
    queue = RunQueue(settings, now_taipei)
    try:
        if service_result == "oom-kill":
            return queue.recover("out_of_memory", OUT_OF_MEMORY)
        return queue.recover("interrupted", INTERRUPTED)
    except DatabaseUnavailable as exc:
        # 下次啟動時還會再回收一次
        log_event(_log, "WARNING", "recover_failed", str(exc))
        return 0
