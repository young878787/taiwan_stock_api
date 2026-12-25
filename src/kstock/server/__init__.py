"""kstock API v2（`/api/v2`）、前端與 K 線分塊，同一個程序送出（ADR 0014）。"""

from kstock.server.app import create_app

__all__ = ["create_app"]
