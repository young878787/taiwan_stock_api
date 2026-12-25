"""單次執行：在工作執行緒跑工作本體，結束後依例外分類做狀態轉移（設計文件 D10／D12）。"""

from __future__ import annotations

import contextvars
import threading
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import datetime, timedelta

from kstock.adapters.official import OfficialClient
from kstock.config.settings import Settings
from kstock.daemon.jobspec import JobSpec
from kstock.daemon.runstore import JobRun, RunStore
from kstock.daemon.scheduler import TRANSIENT_ERRORS
from kstock.ingest.job import JobContext, JobFunction, JobResult, save_payload
from kstock.obs import ErrorType, classify, get_logger, log_event
from kstock.obs.alerts import AlertStore
from kstock.obs.formatter import Masker

RATE_LIMIT_BACKOFF_S = (60, 180, 420)
DEFAULT_RETRY_MIN = 1  # 只給 max_attempts 型工作（契約目前都是 1 次）
QUARANTINE_RULE = "job_quarantined"
# 不寫正本與服務層、不用官方客戶端；卡住時不擋其他工作
NON_WRITERS = frozenset({"maintenance", "database_backup"})
_MISMATCH_KEY = "quality_mismatch"
_PAYLOAD_ERRORS = frozenset(
    {ErrorType.UPSTREAM_SCHEMA_CHANGED, ErrorType.QUALITY_GATE, ErrorType.BUG, ErrorType.RATE_LIMITED}
)
_MAX_MESSAGE = 600
_LOG = get_logger("scheduler", "job")


class Task:
    """可交給 runner 的工作：呼叫即執行，`job` 是工作名稱。"""

    def __init__(self, job: str, function: JobFunction, context: JobContext) -> None:
        self.job = job
        self.function = function
        self.context = context

    def __call__(self) -> JobResult:
        return self.function(self.context)


def start_thread(task: Callable[[], object]) -> Future:
    """在 daemon 執行緒執行並帶上目前的 contextvars（等同 `asyncio.to_thread`）。

    不用 `to_thread`：它的執行緒池在行程結束時會 join，卡住的工作會讓停機永遠等下去。
    """
    future: Future = Future()
    context = contextvars.copy_context()

    def target() -> None:
        try:
            future.set_result(context.run(task))
        except BaseException as exc:
            future.set_exception(exc)

    threading.Thread(target=target, name=f"kstock-job-{getattr(task, 'job', 'task')}", daemon=True).start()
    return future


@dataclass
class Active:
    run: JobRun
    spec: JobSpec
    future: Future
    started: datetime

    def timed_out(self, now: datetime) -> bool:
        return now - self.started >= timedelta(minutes=self.spec.timeout_min)


def retry_delay_s(interval_min: int, throttled: int, retry_after: float | None) -> float:
    """重試間隔（秒）。`throttled` 是含本次在內的連續限流次數（0 = 不是限流）。"""
    delay = interval_min * 60
    if throttled:
        step = RATE_LIMIT_BACKOFF_S[min(throttled, len(RATE_LIMIT_BACKOFF_S)) - 1]
        delay = max(delay, step, retry_after or 0)
    return delay


class Settler:
    """把一次執行的結果寫回 `job_run`、日誌、告警與維運狀態。只在主迴圈執行緒使用。"""

    def __init__(
        self, settings: Settings, runs: RunStore, alerts: AlertStore, official: OfficialClient
    ) -> None:
        self.settings = settings
        self.runs = runs
        self.alerts = alerts
        self.official = official
        self.masker = Masker.from_settings(settings)

    def _describe(self, exc: BaseException) -> str:
        return self.masker.text(f"{type(exc).__name__}: {exc}")[:_MAX_MESSAGE]

    def _save_payload(self, run: JobRun) -> str | None:
        raw = self.official.last
        if raw is None or run.job in NON_WRITERS:
            return None
        try:
            return str(save_payload(self.settings, run.run_id, raw))
        except OSError as exc:  # 現場保存失敗不得蓋掉原本的錯誤
            log_event(_LOG, "ERROR", "payload_save_failed", self._describe(exc), run_id=run.run_id, job=run.job)
            return None

    def success(self, run: JobRun, result: JobResult, started: datetime, now: datetime) -> str:
        self.runs.finish(run.run_id, "success", rows=result.rows)
        if run.job == "cross_check":
            self.runs.set_state(_MISMATCH_KEY, str(int(result.detail.get("mismatch", 0))))
        self.alerts.resolve(QUARANTINE_RULE, run.job)
        log_event(
            _LOG, "INFO", "job_succeeded", "完成",
            rows=result.rows, duration_ms=(now - started).total_seconds() * 1000,
            changed_symbols=len(result.changed_symbols), detail=dict(result.detail),
        )
        return "success"

    def failure(self, run: JobRun, spec: JobSpec, exc: BaseException, now: datetime) -> str:
        """回傳寫入的新狀態。"""
        error = classify(exc)
        message = self._describe(exc)
        payload = None
        if error in _PAYLOAD_ERRORS:
            payload = self._save_payload(run)
            if payload:
                message = f"{message}（現場：{payload}）"
        if error == ErrorType.RATE_LIMITED:
            self.runs.add_rate_limit(run.job)

        if error == ErrorType.HOLIDAY:
            self.runs.finish(run.run_id, "skipped_holiday", error_type=error, message=message)
            log_event(_LOG, "INFO", "job_skipped_holiday", message, error_type=error)
            return "skipped_holiday"
        if error == ErrorType.DATA_CONFLICT:
            # 比對本身完成了，只是有差異：黃燈，不算工作失敗
            self.runs.finish(run.run_id, "success", error_type=error, message=message)
            count = max(int(self.runs.get_state(_MISMATCH_KEY) or 0), 1)
            self.runs.set_state(_MISMATCH_KEY, str(count))
            log_event(_LOG, "WARNING", "job_data_conflict", message, error_type=error)
            return "success"
        if error == ErrorType.QUALITY_GATE:
            self.runs.finish(run.run_id, "quarantined", error_type=error, message=message)
            log_event(_LOG, "ERROR", "job_quarantined", message, error_type=error, exc_info=exc, payload_path=payload)
            self.alerts.raise_alert(QUARANTINE_RULE, run.job, "red", f"{run.job} 被隔離：{message}", run.run_id)
            return "quarantined"

        retry_at = self._retry_at(run, spec, error, exc, now)
        if retry_at is not None:
            throttled = error == ErrorType.RATE_LIMITED
            self.runs.retry_later(run.run_id, retry_at, error_type=error, message=message, throttled=throttled)
            level = "INFO" if error == ErrorType.UPSTREAM_NOT_READY else "WARNING"
            log_event(
                _LOG, level, "job_retry_wait", message,
                error_type=error, next_attempt_at=retry_at.isoformat(), payload_path=payload,
            )
            return "retry_wait"
        self.runs.finish(run.run_id, "failed", error_type=error, message=message)
        log_event(_LOG, "ERROR", "job_failed", message, error_type=error, exc_info=exc, payload_path=payload)
        return "failed"

    def _retry_at(
        self, run: JobRun, spec: JobSpec, error: ErrorType, exc: BaseException, now: datetime
    ) -> datetime | None:
        """下次嘗試時間；不該重試回 None。手動執行只跑一次（使用者可以自己再跑）。"""
        if run.trigger == "manual" or error not in TRANSIENT_ERRORS:
            return None
        if spec.max_attempts is not None and run.attempt >= spec.max_attempts:
            return None
        current = self.runs.get(run.run_id)  # deadline 可能在開始時才設定
        if current.deadline_at is not None and now >= current.deadline_at:
            return None
        throttled = run.throttled + 1 if error == ErrorType.RATE_LIMITED else 0
        interval = spec.interval_min or DEFAULT_RETRY_MIN
        return now + timedelta(seconds=retry_delay_s(interval, throttled, getattr(exc, "retry_after", None)))

    def expire(self, run: JobRun) -> None:
        message = f"超過截止仍未成功。最後一次：{run.message}"[:_MAX_MESSAGE]
        self.runs.finish(run.run_id, "failed", error_type=run.error_type, message=message)
        log_event(
            _LOG, "ERROR", "job_failed", message,
            job=run.job, run_id=run.run_id, trade_date=run.trade_date, error_type=run.error_type,
        )

    def abandon(self, run: JobRun, reason: str) -> None:
        """逾時或停機時放棄一個仍在跑的工作（執行緒無法強制中止）。"""
        payload = self._save_payload(run)
        message = f"{reason}（現場：{payload}）" if payload else reason
        self.runs.finish(run.run_id, "failed", error_type=ErrorType.BUG, message=message, interrupted=True)
        log_event(
            _LOG, "ERROR", "job_failed", message,
            job=run.job, run_id=run.run_id, trade_date=run.trade_date, error_type=ErrorType.BUG,
            payload_path=payload,
        )
