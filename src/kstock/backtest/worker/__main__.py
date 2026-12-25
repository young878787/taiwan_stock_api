"""`python -m kstock.backtest.worker`：前景執行回測服務（由 systemd 管理）。"""

from __future__ import annotations

import argparse
import os
import signal

from kstock.backtest.worker.service import Stuck, Worker, recover_after
from kstock.config.settings import settings
from kstock.db import DatabaseUnavailable, close_all
from kstock.ingest.lock import FileLock
from kstock.obs import classify, get_logger, log_event, setup_logging, shutdown_logging

LOCK_NAME = "backtest.lock"
_log = get_logger("backtest", "main")


def _serve() -> int:
    """資料庫連不上或工作卡死就結束：由 systemd 重啟，排隊中的工作都還在。"""
    lock = FileLock(settings.run_dir / LOCK_NAME)
    if not lock.acquire():
        # 啟動時會把執行中的工作標為失敗，所以不能有第二個服務
        log_event(_log, "ERROR", "already_running", f"回測服務已在執行：{lock.path}", error_type="bug")
        return 1
    worker = Worker(settings)
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, worker.request_stop)
    log_event(_log, "INFO", "worker_started", "回測服務啟動")
    try:
        worker.run_forever()
    except (DatabaseUnavailable, Stuck) as exc:
        log_event(_log, "ERROR", "worker_aborted", f"{type(exc).__name__}: {exc}", error_type=classify(exc))
        return 1
    finally:
        lock.release()
    log_event(_log, "INFO", "worker_stopped", "回測服務停止")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kstock.backtest.worker", description="回測服務")
    parser.add_argument("--recover", action="store_true", help="只把中斷的工作標為失敗（systemd 停止服務後呼叫）")
    args = parser.parse_args(argv)
    setup_logging(settings)
    try:
        if args.recover:
            recover_after(os.environ.get("SERVICE_RESULT", ""), settings)
            return 0
        return _serve()
    finally:
        close_all()
        shutdown_logging()


if __name__ == "__main__":
    raise SystemExit(main())
