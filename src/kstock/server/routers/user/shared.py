"""使用者狀態路由共用：存取層相依、刪除回應、錯誤宣告。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from kstock.server.responses import NO_STORE, errors
from kstock.userstate import UserStateStore

NO_CONTENT = 204
WRITE_ERRORS = errors(413, 415, 422)
DELETE_ERRORS = errors(404, 422)


def _store(request: Request) -> UserStateStore:
    """只看得到目前登入者資料的存取層。"""
    return request.app.state.user_states.of(request.state.user.id)


Store = Annotated[UserStateStore, Depends(_store)]


def deleted(existed: bool) -> Response:
    if not existed:
        raise HTTPException(404, "查無資料")
    return Response(status_code=NO_CONTENT, headers={"Cache-Control": NO_STORE})
