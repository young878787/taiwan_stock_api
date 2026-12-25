"""回測背景工作佇列（設計 D9）：固定數量的工作子程序，狀態寫入 userstate。

- 每個工作槽＝一條派工執行緒＋一個單程序的 `ProcessPoolExecutor`（spawn）。逾時或崩潰只重建
  自己那一槽，不會連帶弄壞另一槽正在跑的工作（共用一個 pool 時，任一程序死亡整個 pool 即失效）。
- 資料庫只由父程序寫入：子程序只計算並回傳結果。
- 停機直接終止子程序、不等工作完成；未完成的紀錄停在 queued／running，
  下次啟動由 `UserStates.fail_interrupted_runs()` 標為失敗。
"""

from __future__ import annotations

import queue
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from multiprocessing import get_context
from multiprocessing.process import BaseProcess

from kstock.backtest.data import BacktestInputError
from kstock.backtest.run import run_strategy
from kstock.backtest.spec import spec_hash
from kstock.config.settings import Settings
from kstock.obs import get_logger, log_event
from kstock.userstate import BacktestRun, StrategySpec, UserStateStore

MAX_WORKERS = 2
DEFAULT_CAPACITY = 8
DEFAULT_TIMEOUT_SECONDS = 120.0
_UNEXPECTED = "回測執行時發生未預期的錯誤，詳情見伺服器日誌"

_log = get_logger("backtest", "worker")


class QueueFull(RuntimeError):
    """排隊＋執行中的工作已達上限，或佇列正在關閉。"""


def execute(spec_doc: dict, settings: Settings) -> dict:
    """子程序進入點：永遠回傳 dict、不拋例外（堆疊以字串帶回父程序寫日誌）。"""
    try:
        return {"ok": True, "result": run_strategy(StrategySpec.model_validate(spec_doc), settings)}
    except BacktestInputError as exc:
        return {"ok": False, "error_type": exc.error_type, "message": str(exc), "traceback": None}
    except Exception:
        return {"ok": False, "error_type": "bug", "message": _UNEXPECTED, "traceback": traceback.format_exc()}


@dataclass(frozen=True)
class _Job:
    store: UserStateStore  # 送件者的存取層：結果只寫回他自己的紀錄
    job_id: str
    request_id: str | None
    spec_doc: dict


class BacktestQueue:
    """`submit()` 立即回傳 queued 紀錄；`close()` 之後不再收件。"""

    def __init__(
        self,
        settings: Settings,
        *,
        workers: int = 1,
        capacity: int = DEFAULT_CAPACITY,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        task: Callable[[dict, Settings], dict] = execute,
    ) -> None:
        self.workers = min(max(workers, 1), MAX_WORKERS)
        self._settings = settings
        self._capacity = capacity
        self._timeout = timeout
        self._task = task
        self._lock = threading.Lock()
        self._jobs: queue.SimpleQueue[_Job | None] = queue.SimpleQueue()
        self._active = 0
        self._stopping = False
        self._pools: list[ProcessPoolExecutor | None] = [None] * self.workers
        self._threads = [
            threading.Thread(target=self._dispatch, args=(slot,), name=f"backtest-{slot}", daemon=True)
            for slot in range(self.workers)
        ]
        for thread in self._threads:
            thread.start()

    def submit(
        self, store: UserStateStore, spec: StrategySpec, *, data_version: str | None, request_id: str | None
    ) -> BacktestRun:
        with self._lock:
            if self._stopping:
                raise QueueFull("服務正在關閉，暫不接受回測")
            if self._active >= self._capacity:
                raise QueueFull(f"回測佇列已滿（上限 {self._capacity} 件），請等現有工作完成後再送出")
            run = store.create_backtest_run(
                spec, spec_hash=spec_hash(spec), data_version=data_version, request_id=request_id
            )
            self._active += 1
        self._jobs.put(_Job(store, run.job_id, request_id, spec.model_dump(mode="json")))
        return run

    def processes(self) -> list[BaseProcess]:
        """目前的工作子程序（停機與測試用）。"""
        with self._lock:
            return [process for pool in self._pools if pool is not None for process in _processes_of(pool)]

    def close(self, grace: float = 5.0) -> None:
        """終止子程序並收掉派工執行緒；不等進行中的工作，最多花約 `grace` 秒。"""
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
            pools = [pool for pool in self._pools if pool is not None]
            self._pools = [None] * self.workers
        deadline = time.monotonic() + grace
        for pool in pools:
            _kill(pool, grace / 2)
        for _ in self._threads:
            self._jobs.put(None)
        for thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))

    # ── 派工執行緒 ──

    def _dispatch(self, slot: int) -> None:
        while (job := self._jobs.get()) is not None:
            if self._stopping:
                continue
            try:
                self._run(slot, job)
            except BaseException as exc:  # 派工執行緒不能死，否則佇列從此停擺
                self._log_failure(job, "bug", exc_info=exc)
                self._try_fail(job)

    def _run(self, slot: int, job: _Job) -> None:
        released = False
        try:
            job.store.update_backtest_run(job.job_id, "running")
            outcome = self._compute(slot, job)
            if outcome is None:  # 停機中：狀態留給下次啟動處理
                return
            self._release()  # 先釋放名額再寫終態：看到完成的呼叫端一定能再送件
            released = True
            if outcome["ok"]:
                result = outcome["result"]
                job.store.update_backtest_run(
                    job.job_id, "done", result=result, data_version=result["data_version"]
                )
            else:
                error = {"error_type": outcome["error_type"], "message": outcome["message"]}
                job.store.update_backtest_run(job.job_id, "failed", error=error)
        finally:
            if not released:
                self._release()

    def _compute(self, slot: int, job: _Job) -> dict | None:
        with self._lock:
            if self._stopping:
                return None
            pool = self._pools[slot]
            if pool is None:
                pool = self._pools[slot] = ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn"))
            future = pool.submit(self._task, job.spec_doc, self._settings)
        done, _ = wait([future], timeout=self._timeout)
        if not done:
            self._discard(slot)
            if self._stopping:
                return None
            self._log_failure(job, "timeout")
            return _failure("timeout", f"回測超過 {self._timeout:g} 秒仍未完成，已中止")
        try:
            outcome = future.result()
        except BrokenProcessPool as exc:
            self._discard(slot)
            if self._stopping:
                return None
            self._log_failure(job, "bug", exc_info=exc)
            return _failure("bug", "回測工作程序意外結束，詳情見伺服器日誌")
        except BaseException as exc:  # 含子程序收到 Ctrl-C 的 KeyboardInterrupt
            self._log_failure(job, "bug", exc_info=exc)
            return _failure("bug", _UNEXPECTED)
        if outcome.get("traceback"):
            self._log_failure(job, outcome["error_type"], traceback=outcome["traceback"])
        return outcome

    def _discard(self, slot: int) -> None:
        with self._lock:
            pool, self._pools[slot] = self._pools[slot], None
        if pool is not None:
            _kill(pool, 2.0)

    def _release(self) -> None:
        with self._lock:
            self._active -= 1

    def _try_fail(self, job: _Job) -> None:
        try:
            job.store.update_backtest_run(job.job_id, "failed", error={"error_type": "bug", "message": _UNEXPECTED})
        except Exception as exc:  # 資料庫寫不進去：紀錄留待下次啟動標為中斷
            self._log_failure(job, "bug", exc_info=exc)

    def _log_failure(self, job: _Job, reason: str, **fields) -> None:
        level = "WARNING" if reason == "timeout" else "ERROR"
        if level == "ERROR":
            fields["error_type"] = "bug"
        log_event(
            _log,
            level,
            "backtest_failed",
            "回測工作失敗",
            job_id=job.job_id,
            request_id=job.request_id,
            reason=reason,
            **fields,
        )


def _failure(error_type: str, message: str) -> dict:
    return {"ok": False, "error_type": error_type, "message": message}


def _processes_of(pool: ProcessPoolExecutor) -> list[BaseProcess]:
    # 3.12 沒有公開的終止介面（3.14 才有 terminate_workers），只能讀私有欄位
    return list((pool._processes or {}).values())


def _kill(pool: ProcessPoolExecutor, grace: float) -> None:
    """不等工作完成地收掉 pool：先 SIGTERM，逾 `grace` 秒仍活著就 SIGKILL。"""
    processes = _processes_of(pool)
    for process in processes:
        process.terminate()
    pool.shutdown(wait=False, cancel_futures=True)
    deadline = time.monotonic() + grace
    for process in processes:
        process.join(max(0.0, deadline - time.monotonic()))
        if process.is_alive():
            process.kill()
            process.join(1.0)
