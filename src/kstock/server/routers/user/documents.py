"""自選股、版面與偏好：整份文件的讀寫。本體即契約文件，只回傳呼叫端實際給過的欄位。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Response

from kstock.server.models import LayoutListResponse, WatchlistListResponse
from kstock.server.responses import errors, uncached
from kstock.server.routers.user.shared import DELETE_ERRORS, NO_CONTENT, WRITE_ERRORS, Store, deleted
from kstock.userstate import Layout, Preference, PreferenceKey, PreferenceRequest, Watchlist

router = APIRouter(prefix="/api/v2/user", tags=["user"])

IdPath = Annotated[str, Path(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]


def _document(model) -> Response:
    if model is None:
        raise HTTPException(404, "查無資料")
    return uncached(model.to_contract())


def _listing(key: str, models: list) -> Response:
    return uncached({key: [m.to_contract() for m in models]})


def _same_id(path_id: str, body_id: str) -> None:
    if path_id != body_id:
        raise HTTPException(422, f"路徑的 {path_id!r} 與本體的 {body_id!r} 不一致")


@router.get("/watchlists", response_model=WatchlistListResponse, responses=errors())
def list_watchlists(store: Store) -> Response:
    return _listing("watchlists", store.list_watchlists())


@router.get("/watchlists/{watchlist_id}", response_model=Watchlist, responses=errors(404, 422))
def get_watchlist(store: Store, watchlist_id: IdPath) -> Response:
    return _document(store.get_watchlist(watchlist_id))


@router.put("/watchlists/{watchlist_id}", response_model=Watchlist, responses=WRITE_ERRORS)
def put_watchlist(store: Store, watchlist_id: IdPath, body: Watchlist) -> Response:
    _same_id(watchlist_id, body.id)
    return _document(store.put_watchlist(body))


@router.delete("/watchlists/{watchlist_id}", status_code=NO_CONTENT, responses=DELETE_ERRORS)
def delete_watchlist(store: Store, watchlist_id: IdPath) -> Response:
    return deleted(store.delete_watchlist(watchlist_id))


@router.get("/layouts", response_model=LayoutListResponse, responses=errors())
def list_layouts(store: Store) -> Response:
    return _listing("layouts", store.list_layouts())


@router.get("/layouts/{layout_id}", response_model=Layout, responses=errors(404, 422))
def get_layout(store: Store, layout_id: IdPath) -> Response:
    return _document(store.get_layout(layout_id))


@router.put("/layouts/{layout_id}", response_model=Layout, responses=WRITE_ERRORS)
def put_layout(store: Store, layout_id: IdPath, body: Layout) -> Response:
    _same_id(layout_id, body.id)
    return _document(store.put_layout(body))


@router.delete("/layouts/{layout_id}", status_code=NO_CONTENT, responses=DELETE_ERRORS)
def delete_layout(store: Store, layout_id: IdPath) -> Response:
    return deleted(store.delete_layout(layout_id))


@router.get("/preferences/{key}", response_model=Preference, responses=errors(422))
def get_preference(store: Store, key: PreferenceKey) -> Response:
    """沒存過時回 200，`value` 與 `updated_at` 都是 null。"""
    return _document(store.get_preference(key))


@router.put("/preferences/{key}", response_model=Preference, responses=WRITE_ERRORS)
def put_preference(store: Store, key: PreferenceKey, body: PreferenceRequest) -> Response:
    """整份覆寫，後寫的為準。"""
    return _document(store.put_preference(key, body.value))
