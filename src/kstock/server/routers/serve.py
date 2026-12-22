"""開發模式的分塊靜態檔（正式環境由 Caddy 直接送）。只公開 `bars/`。"""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from kstock.serving.layout import chunk_files
from kstock.server.routers.common import AppSettings

router = APIRouter(prefix="/serve", include_in_schema=False)

# 契約 symbol_meta.chunks[].url；.br 不能直接請求
_CHUNK = re.compile(r"[0-9]{4}[0-9A-Z]{0,2}\.(tail|hist)\.[0-9a-f]{8,64}\.kbr")
_IMMUTABLE = "public, max-age=31536000, immutable"


def _accepts_br(header: str) -> bool:
    for item in header.split(","):
        coding, _, parameters = item.partition(";")
        if coding.strip().lower() == "br":
            return parameters.replace(" ", "") not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
    return False


@router.api_route("/bars/daily/{name}", methods=["GET", "HEAD"], response_class=FileResponse)
def get_chunk(request: Request, settings: AppSettings, name: str) -> FileResponse:
    if not _CHUNK.fullmatch(name):
        raise HTTPException(404, "查無分塊")
    raw, packed = chunk_files(settings.serve_dir, name)
    headers = {"Cache-Control": _IMMUTABLE, "Vary": "Accept-Encoding"}
    path = raw
    if _accepts_br(request.headers.get("accept-encoding", "")) and packed.is_file():
        path = packed
        headers["Content-Encoding"] = "br"
    # 不跟隨指到分塊資料夾外的 symlink
    if not path.is_file() or path.resolve() != path.parent.resolve() / path.name:
        raise HTTPException(404, "查無分塊")
    return FileResponse(path, media_type="application/octet-stream", headers=headers)
