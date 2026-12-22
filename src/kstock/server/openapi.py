"""產生 contracts/openapi.v2.json。

``uv run python -m kstock.server.openapi`` 寫入；加 ``--check`` 只比對，不一致回傳 1。
內容只由路由與回應模型決定：建立 app 但不進 lifespan，不碰資料目錄。
"""

from __future__ import annotations

import argparse
import json
import sys

from kstock.config import settings
from kstock.server.app import create_app

FILENAME = "openapi.v2.json"


def render() -> str:
    """目前程式對應的 OpenAPI 文件（鍵排序、結尾換行）。不含 /serve 開發掛載。"""
    app = create_app(settings, host="127.0.0.1")
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kstock.server.openapi")
    parser.add_argument("--check", action="store_true", help="只檢查提交版是否過期")
    args = parser.parse_args(argv)
    path = settings.contracts_dir / FILENAME
    text = render()
    if not args.check:
        path.write_text(text, encoding="utf-8")
        sys.stdout.write(f"已寫入 {path}\n")
        return 0
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return 0
    sys.stderr.write(f"{path} 過期，請執行 uv run python -m kstock.server.openapi\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
