"""純 ASGI middleware（BaseHTTPMiddleware 會讓 contextvars 傳不進路由）。

由外到內：`RequestContext`（request_id、存取日誌、指標、500）→ `Guard`（認證、Host、Origin、
Content-Type）→ `BodyLimit`（本體上限）。
"""

from __future__ import annotations

import ipaddress
import re
import secrets
import time
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kstock.obs import get_logger, log_event, request_context
from kstock.obs.metrics import registry
from kstock.server.responses import error

MAX_BODY_BYTES = 1024 * 1024
UNMATCHED = "<unmatched>"
_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

_log = get_logger("api", "access")
_requests = registry.counter("api_requests_total", "API 請求數", ("method", "route", "status"))
latency = registry.summary("api_latency_ms", "API 請求耗時（毫秒）", ("route",))
seen_routes: set[str] = set()


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _loopback_authority(authority: str) -> bool:
    """Host 標頭（可帶埠號）是否指向本機名稱。"""
    try:
        hostname = urlsplit(f"//{authority}").hostname
    except ValueError:
        return False
    return hostname is not None and is_loopback(hostname)


class RequestContext:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = Headers(scope=scope).get("x-request-id", "")
        started = time.perf_counter()
        status = 500
        responded = streaming = False

        with request_context(given if _REQUEST_ID.fullmatch(given) else None) as request_id:

            async def tagged(message: Message) -> None:
                nonlocal status, responded, streaming
                if message["type"] == "http.response.start":
                    status, responded = message["status"], True
                    headers = MutableHeaders(scope=message)
                    streaming = headers.get("content-type", "").startswith("text/event-stream")
                    headers["X-Request-ID"] = request_id
                    headers["X-Content-Type-Options"] = "nosniff"
                await send(message)

            try:
                await self.app(scope, receive, tagged)
            except Exception as exc:
                log_event(_log, "ERROR", "unhandled_error", f"{type(exc).__name__}: {exc}", exc_info=exc)
                if responded:
                    raise
                await error(500, "內部錯誤")(scope, receive, tagged)
            finally:
                self._record(scope, status, (time.perf_counter() - started) * 1000, streaming)

    @staticmethod
    def _record(scope: Scope, status: int, duration_ms: float, streaming: bool) -> None:
        # 只記路徑樣板：實際路徑與 query 可能帶敏感值
        route = getattr(scope.get("route"), "path", UNMATCHED)
        method = scope["method"]
        _requests.inc(method=method, route=route, status=status)
        if not streaming:  # SSE 的「耗時」是連線開著的時間，算進去會把延遲指標拉到以小時計
            seen_routes.add(route)
            latency.observe(duration_ms, route=route)
        log_event(
            _log,
            "INFO",
            "request",
            f"{method} {route} {status}",
            duration_ms=round(duration_ms, 3),
            method=method,
            route=route,
            status=status,
        )


class Guard:
    """有設 token：一律驗 Bearer。沒有 token（只可能綁本機）：Host 必須是本機名稱，擋 DNS rebinding。"""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token.encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (rejected := self._check(scope["method"], Headers(scope=scope))):
            await rejected(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _check(self, method: str, headers: Headers):
        host = headers.get("host", "")
        if self.token:
            scheme, _, given = headers.get("authorization", "").partition(" ")
            # 標頭是以 latin-1 解開的原始位元組
            if scheme.lower() != "bearer" or not secrets.compare_digest(given.encode("latin-1"), self.token):
                return error(401, "需要有效的 Bearer token", {"WWW-Authenticate": "Bearer"})
        elif not _loopback_authority(host):
            return error(403, "未設定 KSTOCK_API_TOKEN 時只接受本機名稱的 Host")
        if method not in _WRITE_METHODS:
            return None
        origin = headers.get("origin")
        if origin is not None and urlsplit(origin).netloc.lower() != host.lower():
            return error(403, "不接受跨站寫入")
        if method != "DELETE":
            media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
            if media_type != "application/json":
                return error(415, "Content-Type 必須是 application/json")
        return None


class BodyLimit:
    """寫入方法的本體先讀完（沒有 Content-Length 的分段傳輸也要算），超過上限回 413。"""

    def __init__(self, app: ASGIApp, limit: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _WRITE_METHODS:
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        chunks: list[bytes] = []
        size = int(declared) if declared.isdigit() else 0
        more = size <= self.limit
        received = 0
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunks.append(message.get("body", b""))
            received += len(chunks[-1])
            size = max(size, received)
            more = message.get("more_body", False) and size <= self.limit
        if size > self.limit:
            await error(413, f"請求本體超過 {self.limit} bytes")(scope, receive, send)
            return
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": b"".join(chunks), "more_body": False}

        await self.app(scope, replay, send)
