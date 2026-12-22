"""kstock API v2（`/api/v2`）。與作業用的 `kstock.api`（v1）分離（設計文件 D9）。"""

from kstock.server.app import create_app

__all__ = ["create_app"]
