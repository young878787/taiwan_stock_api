"""線條：全量／增量讀取、逐條寫入、整組取代與刪除。每次有效寫入都經 `EventHub` 通知其他分頁。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from kstock.server.responses import errors, uncached
from kstock.server.routers.common import SymbolPath
from kstock.server.routers.user.events import Hub
from kstock.server.routers.user.shared import DELETE_ERRORS, NO_CONTENT, WRITE_ERRORS, Store, deleted
from kstock.userstate import DrawingEvent, DrawingOpsRequest, DrawingOpsResponse, DrawingSet, RevisionConflict

router = APIRouter(prefix="/api/v2/user", tags=["user"])

SinceRev = Annotated[int | None, Query(ge=0, description="前端目前的版本；省略＝全量")]
BaseRev = Annotated[int, Query(ge=0, description="這份內容依據的版本；與目前版本不符回 409")]


@router.get("/drawings/{symbol}", response_model=DrawingSet, responses=errors(422))
def get_drawings(store: Store, symbol: SymbolPath, since_rev: SinceRev = None) -> Response:
    """沒有資料時回 200 與空 `items`。"""
    return uncached(store.get_drawings(symbol, since_rev).to_contract())


@router.post("/drawings/{symbol}/ops", response_model=DrawingOpsResponse, responses=WRITE_ERRORS)
def apply_drawing_ops(store: Store, hub: Hub, symbol: SymbolPath, body: DrawingOpsRequest) -> Response:
    """逐條獨立：某一條衝突不影響其他條。"""
    try:
        outcome = store.apply_drawing_ops(symbol, body.ops)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if any(result.status == "applied" for result in outcome.results):
        hub.publish(store.user_id, DrawingEvent(symbol=symbol, rev=outcome.rev, client_id=body.client_id))
    return uncached(outcome.to_contract())


@router.put("/drawings/{symbol}", response_model=DrawingSet, responses=WRITE_ERRORS | errors(409))
def put_drawings(store: Store, hub: Hub, symbol: SymbolPath, body: DrawingSet, base_rev: BaseRev) -> Response:
    """整組取代。前端改用逐條寫入，這裡留給匯入與維護；`base_rev` 必填，避免蓋掉別處的改動。"""
    if symbol != body.symbol:
        raise HTTPException(422, f"路徑的 {symbol!r} 與本體的 {body.symbol!r} 不一致")
    try:
        saved = store.put_drawings(symbol, body, base_rev=base_rev)
    except RevisionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if saved.rev != base_rev:
        hub.publish(store.user_id, DrawingEvent(symbol=symbol, rev=saved.rev, client_id=None))
    return uncached(saved.to_contract())


@router.delete("/drawings/{symbol}", status_code=NO_CONTENT, responses=DELETE_ERRORS)
def delete_drawings(store: Store, hub: Hub, symbol: SymbolPath) -> Response:
    rev = store.delete_drawings(symbol)
    if rev is not None:
        hub.publish(store.user_id, DrawingEvent(symbol=symbol, rev=rev, client_id=None))
    return deleted(rev is not None)
