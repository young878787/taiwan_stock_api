"""K 線分塊：檔名帶內容雜湊、不可變。只送 `bars/daily/` 裡符合命名的檔案，要登入。"""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from kstock.server.routers.common import AppSettings
from kstock.server.static.files import send_file
from kstock.serving.layout import chunk_files

router = APIRouter(prefix="/serve", include_in_schema=False)

# 契約 symbol_meta.chunks[].url；.br 不能直接請求
_CHUNK = re.compile(r"[0-9]{4}[0-9A-Z]{0,2}\.(tail|hist)\.[0-9a-f]{8,64}\.kbr")
# private：要登入才拿得到，不得留在共用的代理快取
_IMMUTABLE = "private, max-age=31536000, immutable"


@router.api_route("/bars/daily/{name}", methods=["GET", "HEAD"], response_class=FileResponse)
def get_chunk(request: Request, settings: AppSettings, name: str) -> FileResponse:
    if not _CHUNK.fullmatch(name):
        raise HTTPException(404, "查無分塊")
    path, _ = chunk_files(settings.serve_dir, name)
    response = send_file(request, path, cache_control=_IMMUTABLE, media_type="application/octet-stream")
    if response is None:
        raise HTTPException(404, "查無分塊")
    return response
