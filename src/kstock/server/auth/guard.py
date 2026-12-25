"""請求把關（純 ASGI）：Host → Origin → 登入狀態 → Content-Type。

- `Host` 必須是本機名稱或 `KSTOCK_ALLOWED_HOSTS` 列出的名稱，擋 DNS rebinding。
- 寫入方法若帶 `Origin` 且與 `Host` 不同源回 403；不開 CORS。
- 前端以 `X-Kstock-User` 標明這一頁代表誰；和登入憑證不同人就回 401。同一個瀏覽器共用一份 Cookie，
  別的分頁換人登入後，舊分頁還沒送完的線條與版面才不會存進另一個人的帳號。
- 資料與功能（`/api`、`/serve`、`/metrics` 底下）除了登入端點之外一律要登入：新路由預設受保護，不靠各自宣告。
  其餘路徑只有前端的靜態檔（`server/static/frontend.py`），不含任何個人或行情資料。
"""

from __future__ import annotations

import ipaddress
from collections.abc import Collection
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from kstock.db import DatabaseUnavailable
from kstock.server.responses import error
from kstock.userstate import Accounts

COOKIE = "kstock_session"
ACTING_AS = "x-kstock-user"
LOGIN_PATH = "/api/v2/auth/login"
_PRIVATE = ("/api", "/serve", "/metrics")
_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
DATABASE_DOWN = "資料庫連不上，請稍後再試"


def is_private(path: str) -> bool:
    return any(path == prefix or path.startswith(f"{prefix}/") for prefix in _PRIVATE)


def needs_sign_in(method: str, path: str) -> bool:
    if path == LOGIN_PATH:
        return False
    return is_private(path) or method not in ("GET", "HEAD")


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def hostname_of(authority: str) -> str | None:
    """`Host` 標頭（可帶埠號）裡的名稱，一律小寫；解析不了回 None。"""
    try:
        return urlsplit(f"//{authority}").hostname
    except ValueError:
        return None


def session_token(headers: Headers) -> str | None:
    try:
        morsel = SimpleCookie(headers.get("cookie", "")).get(COOKIE)
    except CookieError:
        return None
    return morsel.value or None if morsel else None


class Guard:
    def __init__(self, app: ASGIApp, accounts: Accounts, allowed_hosts: Collection[str]) -> None:
        self.app = app
        self._accounts = accounts
        self._allowed = {name.lower() for name in allowed_hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (rejected := await self._check(scope, Headers(scope=scope))):
            await rejected(scope, receive, send)
            return
        await self.app(scope, receive, send)

    async def _check(self, scope: Scope, headers: Headers) -> Response | None:
        method, host = scope["method"], headers.get("host", "")
        name = hostname_of(host)
        if name is None or not (is_loopback(name) or name in self._allowed):
            return error(403, "不接受這個 Host；要用其他名稱連線，請加進 KSTOCK_ALLOWED_HOSTS")
        writing = method in _WRITE_METHODS
        origin = headers.get("origin")
        if writing and origin is not None and urlsplit(origin).netloc.lower() != host.lower():
            return error(403, "不接受跨站寫入")
        if needs_sign_in(method, scope["path"]) and (rejected := await self._sign_in(scope, headers)):
            return rejected
        if writing and method != "DELETE":
            media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
            if media_type != "application/json":
                return error(415, "Content-Type 必須是 application/json")
        return None

    async def _sign_in(self, scope: Scope, headers: Headers) -> Response | None:
        """把使用者放進 `request.state`；每個請求都查資料庫，登出與停用立即生效。"""
        token = session_token(headers)
        if token is None:
            return error(401, "請先登入")
        try:
            user = await run_in_threadpool(self._accounts.session_user, token)
        except DatabaseUnavailable:
            return error(503, DATABASE_DOWN)
        if user is None:
            return error(401, "登入已失效，請重新登入")
        if headers.get(ACTING_AS, user.id) != user.id:
            return error(401, "這個瀏覽器已改由其他帳號登入，請重新載入")
        scope.setdefault("state", {}).update(user=user, session=token)
        return None
