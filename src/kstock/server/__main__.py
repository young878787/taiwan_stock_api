"""`python -m kstock.server [--host 127.0.0.1] [--port 8010] [--dev]`。"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

import uvicorn

from kstock.config.settings import settings
from kstock.db import close_all
from kstock.server.app import create_app


# 停止時最多等進行中的請求這麼久，不拖到 systemd 強殺（TimeoutStopSec=30）
GRACEFUL_SHUTDOWN_S = 5
_STARTUP_FAILURE = 3  # 同 uvicorn.run


class Server(uvicorn.Server):
    """收到停止訊號就先結束 SSE：串流不會自己結束，否則每次重啟都要等滿上限再強制取消。"""

    def handle_exit(self, sig, frame) -> None:
        self.config.app.state.event_hub.close()
        super().handle_exit(sig, frame)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="kstock.server", description="kstock API v2")
    parser.add_argument("--host", default="127.0.0.1", help="非本機位址必須先設 KSTOCK_TLS_CERT 與 KSTOCK_TLS_KEY")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--dev", action="store_true", help="由本程序提供 /serve 分塊（正式環境交給 Caddy）")
    args = parser.parse_args(argv)
    try:
        app = create_app(settings, host=args.host, dev=args.dev)
    except ValueError as exc:
        parser.error(str(exc))
    # 不讓 uvicorn 自行設定日誌：錯誤改走 kstock.obs（server_logs），存取日誌由 middleware 記
    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        ssl_certfile=settings.tls_cert,
        ssl_keyfile=settings.tls_key,
        log_config=None,
        access_log=False,
        log_level="info",
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
    )
    server = Server(config)
    try:
        server.run()
    finally:
        close_all()
    if not server.started:
        sys.exit(_STARTUP_FAILURE)


if __name__ == "__main__":
    main()
