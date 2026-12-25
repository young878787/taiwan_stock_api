"""送單一檔案：瀏覽器支援 brotli 且有同名 `.br` 預壓檔時送壓縮版；不跟隨指到資料夾外的 symlink。"""

from __future__ import annotations

from pathlib import Path

from fastapi import Request
from fastapi.responses import FileResponse

from kstock.server.responses import accepts


def send_file(request: Request, path: Path, *, cache_control: str, media_type: str | None = None) -> FileResponse | None:
    """`path` 不是資料夾裡的一般檔案時回 None。"""
    headers = {"Cache-Control": cache_control, "Vary": "Accept-Encoding"}
    packed = path.with_name(f"{path.name}.br")
    chosen = path
    if accepts(request.headers.get("accept-encoding", ""), "br") and packed.is_file():
        chosen = packed
        headers["Content-Encoding"] = "br"
    if not chosen.is_file() or chosen.resolve() != chosen.parent.resolve() / chosen.name:
        return None
    # 類型依原始檔名判斷：`.br` 只是傳輸編碼
    return FileResponse(chosen, media_type=media_type or _media_type(path), headers=headers)


_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
}


def _media_type(path: Path) -> str:
    """固定對照，不讀作業系統的 MIME 設定（各台機器可能不同，型別錯了瀏覽器會拒絕執行模組）。"""
    return _TYPES.get(path.suffix, "application/octet-stream")
