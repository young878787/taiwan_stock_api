"""線條改動通知與盤中行情（SSE）。

線條事件只送本人，行情送給所有登入者。事件只在本程序內廣播，假設 API 只有一個程序
（deploy/kstock-api.service）。事件不補送：前端重連後以 `since_rev` 取增量，所以漏事件只會慢，不會錯。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Collection
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from kstock.server.responses import NO_STORE, errors
from kstock.userstate import DrawingEvent
from kstock.userstate.accounts import token_hash

router = APIRouter(prefix="/api/v2/user", tags=["user"])

HEARTBEAT_S = 25.0
RETRY_MS = 2000
_QUEUE_SIZE = 256


@dataclass(frozen=True)
class _Subscriber:
    user_id: str
    session: bytes  # 登入 token 的雜湊
    loop: asyncio.AbstractEventLoop


class EventHub:
    """執行緒安全的廣播：寫入路由在 threadpool 執行，訂閱者各自在事件迴圈等佇列。"""

    def __init__(self) -> None:
        self._subscribers: dict[asyncio.Queue[str | None], _Subscriber] = {}
        self._closed = False

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)

    def sessions(self) -> set[bytes]:
        return {subscriber.session for subscriber in list(self._subscribers.values())}

    def publish(self, user_id: str, event: DrawingEvent) -> None:
        """線條改動：只送給本人的所有連線。"""
        message = f"event: drawings\ndata: {json.dumps(event.to_contract())}\n\n"
        self._send(message, lambda subscriber: subscriber.user_id == user_id)

    def drop(self, sessions: Collection[bytes]) -> None:
        """結束這些登入狀態的連線。"""
        self._send(None, lambda subscriber: subscriber.session in sessions)

    def drop_user(self, user_id: str) -> None:
        self._send(None, lambda subscriber: subscriber.user_id == user_id)

    def publish_quotes(self, document: dict) -> None:
        """盤中行情（契約 `live_quotes`）。漏掉的事件不補送，前端重連後重新查一次。"""
        self._send(f"event: quote\ndata: {json.dumps(document, separators=(',', ':'))}\n\n")

    def close(self) -> None:
        """結束所有串流。"""
        self._closed = True
        self._send(None)

    def _send(self, message: str | None, wanted: Callable[[_Subscriber], bool] = lambda _: True) -> None:
        for queue, subscriber in list(self._subscribers.items()):
            if not wanted(subscriber):
                continue
            try:
                subscriber.loop.call_soon_threadsafe(self._offer, queue, message)
            except RuntimeError:  # 事件迴圈已關閉
                self._subscribers.pop(queue, None)

    def _offer(self, queue: asyncio.Queue[str | None], message: str | None) -> None:
        if queue.full():  # 讀得太慢：斷線讓前端重連後取增量，不無限累積
            while not queue.empty():
                queue.get_nowait()
            message = None
        queue.put_nowait(message)

    async def stream(self, user_id: str, session: bytes, heartbeat_s: float = HEARTBEAT_S) -> AsyncIterator[str]:
        if self._closed:
            return
        queue: asyncio.Queue[str | None] = asyncio.Queue(_QUEUE_SIZE)
        self._subscribers[queue] = _Subscriber(user_id, session, asyncio.get_running_loop())
        try:
            yield f"retry: {RETRY_MS}\n: connected\n\n"
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), heartbeat_s)
                except TimeoutError:
                    message = ": ping\n\n"
                if message is None:
                    return
                yield message
        finally:
            self._subscribers.pop(queue, None)


def _hub(request: Request) -> EventHub:
    return request.app.state.event_hub


Hub = Annotated[EventHub, Depends(_hub)]
_STREAM = {
    200: {
        "description": "`event: drawings`，data 見 contracts/api/drawing_event.schema.json；`event: quote`，data 見 "
        "contracts/api/live_quotes.schema.json；每 25 秒一則註解心跳",
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
    }
}


# ast-grep-ignore: routes-must-be-sync  # 理由：本體只建立 SSE 串流、不做 I/O，串流本來就在事件迴圈上跑
@router.get("/events", response_class=StreamingResponse, responses=_STREAM | errors())
async def user_events(request: Request, hub: Hub) -> StreamingResponse:
    """`X-Accel-Buffering` 讓中間的代理不要緩衝。"""
    headers = {"Cache-Control": NO_STORE, "X-Accel-Buffering": "no"}
    stream = hub.stream(request.state.user.id, token_hash(request.state.session))
    return StreamingResponse(stream, media_type="text/event-stream", headers=headers)
