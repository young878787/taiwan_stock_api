"""回應共用：JSON 序列化、gzip、內容雜湊 ETag／304、行情回應的記憶體快取、進行中計算的共用、錯誤本體（contracts/api/error.schema.json）。"""

from __future__ import annotations

import gzip
import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, TypeVar

from fastapi import Request, Response

from kstock.obs import current_context
from kstock.server.models import ErrorBody

T = TypeVar("T")

JSON_TYPE = "application/json"
NO_STORE = "no-store"
_REVALIDATE = "no-cache"
MIN_GZIP_BYTES = 1024
CACHE_BYTES = 128 * 1024 * 1024
_COMPRESSIBLE = (JSON_TYPE, "text/csv", "text/plain")

accepts_gzip: ContextVar[bool] = ContextVar("accepts_gzip", default=False)
"""這個請求收不收 gzip；由 `RequestContext` 設定。"""


def accepts(header: str, coding: str) -> bool:
    """`Accept-Encoding` 是否接受這種壓縮（`q=0` 是明確拒絕）。"""
    for item in header.split(","):
        name, _, parameters = item.partition(";")
        if name.strip().lower() == coding:
            return parameters.replace(" ", "") not in ("q=0", "q=0.0", "q=0.00", "q=0.000")
    return False


def dumps(document: Any) -> bytes:
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


@dataclass(frozen=True)
class Payload:
    """準備好的本體與壓縮版；`packed` 為 None 表示不值得壓縮。"""

    body: bytes
    packed: bytes | None
    media_type: str
    digest: str

    @property
    def size(self) -> int:
        return len(self.body) + len(self.packed or b"")


def payload(body: bytes, media_type: str = JSON_TYPE) -> Payload:
    return Payload(body, _pack(body, media_type), media_type, hashlib.sha256(body).hexdigest()[:32])


def _pack(body: bytes, media_type: str) -> bytes | None:
    if len(body) <= MIN_GZIP_BYTES or media_type.partition(";")[0] not in _COMPRESSIBLE:
        return None
    return gzip.compress(body, compresslevel=6, mtime=0)


def _encoded(body: bytes, packed: bytes | None) -> tuple[bytes, dict[str, str]]:
    if packed is None:
        return body, {}
    if not accepts_gzip.get():
        return body, {"Vary": "Accept-Encoding"}
    return packed, {"Vary": "Accept-Encoding", "Content-Encoding": "gzip"}


def _matches(header: str | None, digest: str) -> bool:
    """If-None-Match 用弱比較（RFC 9110 §13.1.2）；同一內容的壓縮版與原始版都算相符。"""
    if not header:
        return False
    candidates = [item.strip().removeprefix("W/") for item in header.split(",")]
    return "*" in candidates or f'"{digest}"' in candidates or f'"{digest}-gzip"' in candidates


def respond(request: Request, ready: Payload) -> Response:
    """強 ETag＝內容雜湊（壓縮版另加字尾）；要求瀏覽器每次重新驗證，相同就回 304。"""
    content, headers = _encoded(ready.body, ready.packed)
    suffix = "-gzip" if "Content-Encoding" in headers else ""
    headers |= {"ETag": f'"{ready.digest}{suffix}"', "Cache-Control": _REVALIDATE}
    if _matches(request.headers.get("if-none-match"), ready.digest):
        headers.pop("Content-Encoding", None)
        return Response(status_code=304, headers=headers)
    return Response(content, media_type=ready.media_type, headers=headers)


def cached(request: Request, body: bytes, media_type: str = JSON_TYPE) -> Response:
    return respond(request, payload(body, media_type))


def uncached(document: Any, status_code: int = 200) -> Response:
    body = dumps(document)
    content, headers = _encoded(body, _pack(body, JSON_TYPE) if accepts_gzip.get() else None)
    return Response(content, status_code=status_code, media_type=JSON_TYPE, headers={**headers, "Cache-Control": NO_STORE})


class ResponseCache:
    """行情回應的記憶體快取：總量有上限、最久沒用的先丟；某個來源的版本一換，它的舊內容全部丟掉。

    同一份內容同時有多人要時只算一次，其他人等結果；計算失敗不快取，下一個等的人自己再算。
    """

    def __init__(self, max_bytes: int = CACHE_BYTES) -> None:
        self.max_bytes = max_bytes
        self.size = 0
        self._entries: OrderedDict[tuple, Payload] = OrderedDict()  # 鍵的第一項是來源
        self._versions: dict[str, str] = {}
        self._building: dict[tuple, list] = {}  # 鍵 → [鎖, 使用中的人數]
        self._lock = threading.Lock()

    def get(self, source: str, version: str, key: tuple, build: Callable[[], tuple[str, Payload]]) -> Payload:
        """`build` 回傳（實際讀到的版本, 內容）：讀取期間剛好換版時，內容不會記在舊版名下。"""
        key = (source, *key)
        if (hit := self._find(source, version, key)) is not None:
            return hit
        with self._lock:
            slot = self._building.setdefault(key, [threading.Lock(), 0])
            slot[1] += 1
        try:
            with slot[0]:
                if (hit := self._find(source, version, key)) is not None:
                    return hit
                built, ready = build()
                self._keep(source, built, key, ready)
                return ready
        finally:
            with self._lock:
                slot[1] -= 1
                if slot[1] == 0:
                    del self._building[key]

    def _find(self, source: str, version: str, key: tuple) -> Payload | None:
        with self._lock:
            if self._versions.get(source) != version:
                self._drop(source)
                self._versions[source] = version
            if (hit := self._entries.get(key)) is not None:
                self._entries.move_to_end(key)
            return hit

    def _keep(self, source: str, version: str, key: tuple, ready: Payload) -> None:
        with self._lock:
            if self._versions.get(source) != version or ready.size > self.max_bytes:
                return
            if (old := self._entries.pop(key, None)) is not None:
                self.size -= old.size
            self._entries[key] = ready
            self.size += ready.size
            while self.size > self.max_bytes:
                self.size -= self._entries.popitem(last=False)[1].size

    def _drop(self, source: str) -> None:
        for key in [k for k in self._entries if k[0] == source]:
            self.size -= self._entries.pop(key).size


class InFlight:
    """同時到達的相同計算只做一次：後到的人等進行中的那一份。

    成功或失敗都立即釋放，不留下結果；下一個請求重新計算。等的人和計算的人得到同樣的結果或錯誤。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: Future | None = None

    def run(self, build: Callable[[], T]) -> T:
        with self._lock:
            running, mine = self._running, Future()
            if running is None:
                self._running = mine
        if running is not None:
            return running.result()
        try:
            result = build()
        except BaseException as exc:
            self._release()
            mine.set_exception(exc)
            raise
        self._release()
        mine.set_result(result)
        return result

    def _release(self) -> None:
        with self._lock:
            self._running = None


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
    429: "同時進行的查詢太多",
    503: "資料尚未建置，或資料庫連不上",
}


def errors(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """路由的 OpenAPI 錯誤回應宣告；401／403 全部路由都可能回。"""
    codes = sorted({401, 403, *status_codes})
    return {code: {"model": ErrorBody, "description": _DESCRIPTIONS[code]} for code in codes}


NOT_MODIFIED: dict[int | str, dict[str, Any]] = {304: {"description": "內容未變（If-None-Match 相符）"}}
