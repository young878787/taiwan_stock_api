"""`python -m kstock.daemon`：前景執行常駐採集服務（由 systemd 管理）。"""

from __future__ import annotations

import argparse
import asyncio
import signal

from kstock.config.settings import settings
from kstock.daemon.registry import default_registry
from kstock.daemon.sdnotify import Notifier
from kstock.daemon.service import Service
from kstock.obs import setup_logging, shutdown_logging


async def _serve(service: Service) -> None:
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, service.request_stop)
    await service.run()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kstock.daemon", description="常駐採集服務")
    parser.add_argument("--foreground", action="store_true", help="前景執行（預設即前景，給 unit 檔明示用）")
    parser.parse_args(argv)
    setup_logging(settings)
    try:
        asyncio.run(_serve(Service(settings, default_registry(settings), notifier=Notifier())))
    finally:
        shutdown_logging()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
