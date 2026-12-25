"""`python -m kstock.daemon`：前景執行常駐採集服務（由 systemd 管理）。"""

from __future__ import annotations

import argparse
import asyncio
import signal

from kstock.config.settings import settings
from kstock.daemon.registry import default_registry
from kstock.daemon.sdnotify import Notifier
from kstock.daemon.service import Service
from kstock.db import DatabaseUnavailable
from kstock.obs import classify, get_logger, log_event, setup_logging, shutdown_logging


async def _serve(service: Service) -> None:
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, service.request_stop)
    await service.run()


def _run() -> int:
    """資料庫連不上就結束：由 systemd 每 10 秒重啟，恢復後照補跑規則接續。"""
    try:
        asyncio.run(_serve(Service(settings, default_registry(settings), notifier=Notifier())))
    except DatabaseUnavailable as exc:
        log_event(get_logger("scheduler", "daemon"), "ERROR", "database_unavailable", str(exc), error_type=classify(exc))
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kstock.daemon", description="常駐採集服務")
    parser.add_argument("--foreground", action="store_true", help="前景執行（預設即前景，給 unit 檔明示用）")
    parser.parse_args(argv)
    setup_logging(settings)
    try:
        return _run()
    finally:
        shutdown_logging()


if __name__ == "__main__":
    raise SystemExit(main())
