"""登入、登出、目前使用者、改密碼。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from kstock.obs import get_logger, log_event
from kstock.server.auth.guard import COOKIE, LOGIN_PATH, session_token
from kstock.server.auth.throttle import LoginThrottle
from kstock.server.models import AuthUser, ErrorBody, LoginRequest, PasswordRequest
from kstock.server.responses import NO_STORE, errors, uncached
from kstock.server.routers.user.events import Hub
from kstock.userstate import Accounts, User
from kstock.userstate.accounts import token_hash, username_key

router = APIRouter(tags=["auth"])

# 到期由伺服器判斷（30 天沒使用）；Cookie 只要活得比它久，取瀏覽器允許的上限 400 天
_COOKIE_AGE_S = 400 * 24 * 3600
_TOO_MANY = {429: {"model": ErrorBody, "description": "這個帳號錯誤次數過多，暫停登入"}}
_log = get_logger("api", "auth")


def _accounts(request: Request) -> Accounts:
    return request.app.state.accounts


def _throttle(request: Request) -> LoginThrottle:
    return request.app.state.login_throttle


def current_user(request: Request) -> User:
    """`Guard` 已驗過；沒有的話是路由接錯了，寧可 500 也不能當成匿名放行。"""
    return request.state.user


def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if not user.is_admin:
        raise HTTPException(403, "只有管理者可以查看")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
AccountStore = Annotated[Accounts, Depends(_accounts)]
Throttle = Annotated[LoginThrottle, Depends(_throttle)]


def _document(user: User) -> dict:
    return {"user_id": user.id, "username": user.username, "role": user.role}


def _signed_in(request: Request, accounts: Accounts, user: User) -> Response:
    token = accounts.open_session(user.id)
    if token is None:
        raise HTTPException(401, "帳號或密碼錯誤")
    response = uncached(_document(user))
    response.set_cookie(
        COOKIE, token, max_age=_COOKIE_AGE_S, path="/", httponly=True, samesite="strict", secure=request.url.scheme == "https"
    )
    return response


def _admit(throttle: LoginThrottle, key: str) -> None:
    if (wait := throttle.admit(key)) is not None:
        log_event(_log, "WARNING", "login_throttled", "同一帳號連續登入失敗，暫停登入")
        raise HTTPException(429, "錯誤次數過多，請稍後再試", {"Retry-After": str(wait)})


@router.post(LOGIN_PATH, response_model=AuthUser, responses=errors(413, 415, 422, 503) | _TOO_MANY)
def login(request: Request, body: LoginRequest, accounts: AccountStore, throttle: Throttle) -> Response:
    key = username_key(body.username.strip())
    _admit(throttle, key)
    user = accounts.verify(body.username, body.password)
    if user is None:
        # 不記帳號名稱：使用者可能把密碼打在帳號欄
        log_event(_log, "WARNING", "login_failed", "登入失敗")
        raise HTTPException(401, "帳號或密碼錯誤")
    throttle.clear(key)
    if (previous := session_token(request.headers)) is not None:
        accounts.close_session(previous)
    log_event(_log, "INFO", "login_succeeded", "登入", user_id=user.id)
    return _signed_in(request, accounts, user)


@router.get("/api/v2/auth/me", response_model=AuthUser, responses=errors(503))
def me(user: CurrentUser) -> Response:
    return uncached(_document(user))


@router.post("/api/v2/auth/logout", status_code=204, responses=errors(415, 503))
def logout(request: Request, accounts: AccountStore, hub: Hub) -> Response:
    accounts.close_session(request.state.session)
    hub.drop({token_hash(request.state.session)})
    response = Response(status_code=204, headers={"Cache-Control": NO_STORE})
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return response


@router.post("/api/v2/auth/password", response_model=AuthUser, responses=errors(413, 415, 422, 503) | _TOO_MANY)
def change_password(
    request: Request, body: PasswordRequest, user: CurrentUser, accounts: AccountStore, throttle: Throttle, hub: Hub
) -> Response:
    """成功後所有裝置登出，這個瀏覽器換發新的登入憑證。"""
    key = username_key(user.username)
    _admit(throttle, key)
    if accounts.verify(user.username, body.current_password) is None:
        raise HTTPException(403, "目前的密碼不正確")
    throttle.clear(key)
    accounts.set_password(user.id, body.new_password)
    hub.drop_user(user.id)
    log_event(_log, "INFO", "password_changed", "已改密碼，其他裝置登出", user_id=user.id)
    return _signed_in(request, accounts, user)
