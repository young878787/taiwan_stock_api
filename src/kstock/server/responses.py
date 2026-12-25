"""回應共用：JSON 序列化、內容雜湊 ETag／304、錯誤本體（contracts/api/error.schema.json）。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import Request, Response

from kstock.obs import current_context
from kstock.server.models import ErrorBody

JSON_TYPE = "application/json"
NO_STORE = "no-store"
_REVALIDATE = "no-cache"


def dumps(document: Any) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _matches(header: str | None, etag: str) -> bool:
    """If-None-Match 用弱比較（RFC 9110 §13.1.2）。"""
    if not header:
        return False
    candidates = [item.strip().removeprefix("W/") for item in header.split(",")]
    return "*" in candidates or etag in candidates


def cached(request: Request, body: bytes, media_type: str = JSON_TYPE) -> Response:
    """強 ETag＝內容雜湊；要求瀏覽器每次重新驗證，相同就回 304。"""
    etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
    headers = {"ETag": etag, "Cache-Control": _REVALIDATE}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type=media_type, headers=headers)


def uncached(document: Any, status_code: int = 200) -> Response:
    return Response(dumps(document), status_code=status_code, media_type=JSON_TYPE, headers={"Cache-Control": NO_STORE})


def error(status_code: int, detail: Any, headers: dict[str, str] | None = None) -> Response:
    document = {"detail": detail}
    if request_id := current_context().get("request_id"):
        document["request_id"] = request_id
    response = uncached(document, status_code)
    response.headers.update(headers or {})
    return response


_DESCRIPTIONS = {
    401: "尚未登入、登入已失效，或帳號密碼錯誤",
    403: "Host 或 Origin 不被允許，或只限管理者",
    404: "查無資料",
    409: "版本不符：內容已被別處更新",
    413: "請求本體過大",
    415: "需為 application/json",
    422: "參數或本體不合格式",
    503: "資料尚未建置，或資料庫連不上",
}


def errors(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """路由的 OpenAPI 錯誤回應宣告；401／403 全部路由都可能回。"""
    codes = sorted({401, 403, *status_codes})
    return {code: {"model": ErrorBody, "description": _DESCRIPTIONS[code]} for code in codes}


NOT_MODIFIED: dict[int | str, dict[str, Any]] = {304: {"description": "內容未變（If-None-Match 相符）"}}
