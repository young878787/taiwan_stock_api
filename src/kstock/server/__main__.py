"""`python -m kstock.server [--host 127.0.0.1] [--port 8010] [--dev]`。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

import uvicorn

from kstock.config.settings import settings
from kstock.server.app import create_app


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="kstock.server", description="kstock API v2")
    parser.add_argument("--host", default="127.0.0.1", help="非本機位址必須先設 KSTOCK_API_TOKEN")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--dev", action="store_true", help="由本程序提供 /serve 分塊（正式環境交給 Caddy）")
    args = parser.parse_args(argv)
    try:
        app = create_app(settings, host=args.host, dev=args.dev)
    except ValueError as exc:
        parser.error(str(exc))
    # 不讓 uvicorn 自行設定日誌：錯誤改走 kstock.obs（server_logs），存取日誌由 middleware 記
    uvicorn.run(app, host=args.host, port=args.port, log_config=None, access_log=False, log_level="info")


if __name__ == "__main__":
    main()
