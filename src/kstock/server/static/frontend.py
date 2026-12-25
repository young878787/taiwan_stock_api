"""前端（`web/dist`）：掛在路由器的預設處理，沒有任何路由符合時才輪到它。

- `/assets/<檔名>`：檔名帶雜湊，長期快取；不存在就 404，不回 `index.html`（否則瀏覽器會把 HTML 當程式執行）。
- `/api`、`/serve`、`/metrics` 底下：404。
- 其餘：`index.html`，每次重新驗證。
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from kstock.server.auth.guard import is_private
from kstock.server.static.files import send_file

_ASSET = re.compile(r"/assets/([A-Za-z0-9_-][A-Za-z0-9._-]*)")
_IMMUTABLE = "public, max-age=31536000, immutable"
_REVALIDATE = "no-cache"


class Frontend:
    def __init__(self, dist: Path) -> None:
        self.dist = dist

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            raise HTTPException(404, "查無此路徑")
        response = await run_in_threadpool(self.respond, Request(scope))
        await response(scope, receive, send)

    def respond(self, request: Request) -> FileResponse:
        path = request.scope["path"]  # 與 `Guard` 判斷的是同一個值
        if request.method not in ("GET", "HEAD") or is_private(path):
            raise HTTPException(404, "查無此路徑")
        if path == "/assets" or path.startswith("/assets/"):
            name = _ASSET.fullmatch(path)
            found = send_file(request, self.dist / "assets" / name[1], cache_control=_IMMUTABLE) if name else None
            if found is None:
                raise HTTPException(404, "查無此檔案")
            return found
        index = send_file(request, self.dist / "index.html", cache_control=_REVALIDATE)
        if index is None:
            raise HTTPException(503, "前端尚未建置：請執行 pnpm -C web build")
        return index
