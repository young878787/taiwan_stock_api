"""`ops rerun`：daemon 在跑（鎖被占用）就排隊給它執行，否則自己拿鎖直接執行。"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from typing import TextIO

from kstock.config.settings import Settings
from kstock.daemon.runstore import DONE_STATES, JobRun, RunStore
from kstock.daemon.service import Service
from kstock.ingest.job import JobFunction
from kstock.ingest.lock import CollectorLock
from kstock.obs import Clock

POLL_S = 2.0
WAIT_LIMIT_S = 6 * 3600
_OK_STATES = ("success", "skipped_holiday")
_held_until_exit: list[CollectorLock] = []  # 保留參照：鎖物件被回收就等於放鎖


def _report(run: JobRun, out: TextIO) -> int:
    print(f"{run.job} {run.trade_date} → {run.state}（run_id={run.run_id}）", file=out)
    if run.message:
        print(run.message, file=out)
    if run.state not in _OK_STATES:
        print(f"完整日誌：python -m kstock.ops logs --run {run.run_id}", file=out)
    return 0 if run.state in _OK_STATES else 1


def rerun(
    settings: Settings,
    job: str,
    trade_date: date,
    *,
    registry: Mapping[str, JobFunction],
    clock: Clock,
    sleep: Callable[[float], None],
    out: TextIO,
    wait: bool = True,
) -> int:
    """回傳結束碼：0 成功（或休市、只排隊），1 失敗、隔離或等不到結果。"""
    lock = CollectorLock(settings)
    runs = RunStore.from_settings(settings, clock=clock)

    def run_here(run_id: str) -> int:
        service = Service(settings, registry, clock=clock, sleep=sleep)
        try:
            service.run_manual(run_id)
        finally:
            service.runs.close()
            if service.has_stuck_job:  # 逾時的執行緒可能還在寫：鎖留到行程結束
                _held_until_exit.append(lock)
        return _report(runs.get(run_id), out)

    try:
        if lock.acquire():
            return run_here(runs.add(job, trade_date, "manual"))

        request_id = runs.add_rerun_request(job, trade_date)
        print(f"collector 鎖被占用，已排隊（請求 #{request_id}）", file=out)
        if not wait:
            return 0
        waited = 0.0
        while waited <= WAIT_LIMIT_S:
            run_id = runs.get_rerun_request(request_id)["run_id"]
            run = runs.get(run_id) if run_id else None
            if run is not None and run.state in DONE_STATES:
                return _report(run, out)
            if lock.acquire():  # 持鎖者結束了
                if run_id is None:
                    return run_here(runs.claim_request(request_id))
                run = runs.get(run_id)
                if run.state in DONE_STATES:
                    return _report(run, out)
                print(f"執行中的 daemon 已結束，結果未知（run_id={run_id}）；下次啟動會回收這筆紀錄", file=out)
                return 1
            sleep(POLL_S)
            waited += POLL_S
        print(f"等待超過 {WAIT_LIMIT_S / 3600:g} 小時；請求 #{request_id} 仍在排隊", file=out)
        return 1
    finally:
        runs.close()
        if lock not in _held_until_exit:
            lock.release()
