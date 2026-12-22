"""自選股、版面、線條（`kstock.userstate`）。本體即契約文件，只回傳呼叫端實際給過的欄位。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response

from kstock.server.models import LayoutListResponse, WatchlistListResponse
from kstock.server.responses import NO_STORE, errors, uncached
from kstock.server.routers.common import SymbolPath
from kstock.userstate import DrawingSet, Layout, UserStateStore, Watchlist

router = APIRouter(prefix="/api/v2/user", tags=["user"])

IdPath = Annotated[str, Path(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]


def _store(request: Request) -> UserStateStore:
    return request.app.state.user_store


Store = Annotated[UserStateStore, Depends(_store)]
_NO_CONTENT = 204
_WRITE_ERRORS = errors(413, 415, 422)
_DELETE_ERRORS = errors(404, 422)


def _document(model) -> Response:
    if model is None:
        raise HTTPException(404, "查無資料")
    return uncached(model.to_contract())


def _listing(key: str, models: list) -> Response:
    return uncached({key: [m.to_contract() for m in models]})


def _deleted(existed: bool) -> Response:
    if not existed:
        raise HTTPException(404, "查無資料")
    return Response(status_code=_NO_CONTENT, headers={"Cache-Control": NO_STORE})


def _same_id(path_id: str, body_id: str) -> None:
    if path_id != body_id:
        raise HTTPException(422, f"路徑的 {path_id!r} 與本體的 {body_id!r} 不一致")


@router.get("/watchlists", response_model=WatchlistListResponse, responses=errors())
def list_watchlists(store: Store) -> Response:
    return _listing("watchlists", store.list_watchlists())


@router.get("/watchlists/{watchlist_id}", response_model=Watchlist, responses=errors(404, 422))
def get_watchlist(store: Store, watchlist_id: IdPath) -> Response:
    return _document(store.get_watchlist(watchlist_id))


@router.put("/watchlists/{watchlist_id}", response_model=Watchlist, responses=_WRITE_ERRORS)
def put_watchlist(store: Store, watchlist_id: IdPath, body: Watchlist) -> Response:
    _same_id(watchlist_id, body.id)
    return _document(store.put_watchlist(body))


@router.delete("/watchlists/{watchlist_id}", status_code=_NO_CONTENT, responses=_DELETE_ERRORS)
def delete_watchlist(store: Store, watchlist_id: IdPath) -> Response:
    return _deleted(store.delete_watchlist(watchlist_id))


@router.get("/layouts", response_model=LayoutListResponse, responses=errors())
def list_layouts(store: Store) -> Response:
    return _listing("layouts", store.list_layouts())


@router.get("/layouts/{layout_id}", response_model=Layout, responses=errors(404, 422))
def get_layout(store: Store, layout_id: IdPath) -> Response:
    return _document(store.get_layout(layout_id))


@router.put("/layouts/{layout_id}", response_model=Layout, responses=_WRITE_ERRORS)
def put_layout(store: Store, layout_id: IdPath, body: Layout) -> Response:
    _same_id(layout_id, body.id)
    return _document(store.put_layout(body))


@router.delete("/layouts/{layout_id}", status_code=_NO_CONTENT, responses=_DELETE_ERRORS)
def delete_layout(store: Store, layout_id: IdPath) -> Response:
    return _deleted(store.delete_layout(layout_id))


@router.get("/drawings/{symbol}", response_model=DrawingSet, responses=errors(422))
def get_drawings(store: Store, symbol: SymbolPath) -> Response:
    """沒有資料時回 200 與空 `items`。"""
    empty = DrawingSet(schema_version=1, symbol=symbol, interval="1d", items=[])
    return _document(store.get_drawings(symbol) or empty)


@router.put("/drawings/{symbol}", response_model=DrawingSet, responses=_WRITE_ERRORS)
def put_drawings(store: Store, symbol: SymbolPath, body: DrawingSet) -> Response:
    _same_id(symbol, body.symbol)
    return _document(store.put_drawings(symbol, body))


@router.delete("/drawings/{symbol}", status_code=_NO_CONTENT, responses=_DELETE_ERRORS)
def delete_drawings(store: Store, symbol: SymbolPath) -> Response:
    return _deleted(store.delete_drawings(symbol))
