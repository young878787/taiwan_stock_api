"""標的清單、meta、任意區間日K、籌碼。"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response

from kstock.serving import encode_kbr1
from kstock.serving.layout import meta_path, symbols_path
from kstock.server.data import BAR_COLUMNS, between, chip_columns, dates, numbers, read_symbol, shares
from kstock.server.models import Adjust, BarsResponse, ChipsKind, ChipsResponse, SymbolListResponse, SymbolMeta
from kstock.server.responses import NOT_MODIFIED, cached, dumps, errors
from kstock.server.routers.common import (
    AppSettings,
    DateQuery,
    SymbolPath,
    check_range,
    load_bars,
    require_data_version,
)

router = APIRouter(prefix="/api/v2", tags=["market"])

_KBR = "application/octet-stream"
_NOT_BUILT = "服務層尚未建置"


@router.get("/symbols", response_model=SymbolListResponse, responses={**NOT_MODIFIED, **errors(503)})
def get_symbols(request: Request, settings: AppSettings) -> Response:
    """全部標的清單（服務層預建檔原樣回傳）。"""
    try:
        return cached(request, symbols_path(settings.serve_dir).read_bytes())
    except FileNotFoundError:
        raise HTTPException(503, _NOT_BUILT) from None


@router.get("/symbols/{symbol}/meta", response_model=SymbolMeta, responses={**NOT_MODIFIED, **errors(404, 422, 503)})
def get_symbol_meta(request: Request, settings: AppSettings, symbol: SymbolPath) -> Response:
    """分塊位置、復權事件與基本資料。"""
    try:
        return cached(request, meta_path(settings.serve_dir, symbol).read_bytes())
    except FileNotFoundError:
        if not symbols_path(settings.serve_dir).is_file():
            raise HTTPException(503, _NOT_BUILT) from None
        raise HTTPException(404, f"symbol {symbol} 不存在") from None


@router.get(
    "/bars/{symbol}",
    response_model=BarsResponse,
    responses={
        200: {"content": {_KBR: {"schema": {"type": "string", "format": "binary"}}}},
        **NOT_MODIFIED,
        **errors(404, 422, 503),
    },
)
def get_bars(
    request: Request,
    settings: AppSettings,
    symbol: SymbolPath,
    interval: Literal["1d"] = "1d",
    start: DateQuery = None,
    end: DateQuery = None,
    adjust: Adjust = "none",
    format: Literal["json", "kbr"] = "json",
) -> Response:
    """任意區間日K，直接讀正本。`format=kbr` 回 KBR1（只支援原始價）。"""
    check_range(start, end)
    if format == "kbr" and adjust != "none":
        raise HTTPException(422, "KBR1 只存 0.01 元整數倍的原始價，復權資料請用 format=json")
    bars = between(load_bars(request, settings, symbol, adjust), start, end)
    if format == "kbr":
        return cached(request, encode_kbr1(bars), _KBR)
    columns = {"date": dates(bars["date"])}
    columns |= {name: numbers(bars[name]) for name in BAR_COLUMNS[1:]}
    document = {
        "schema_version": 1,
        "symbol": symbol,
        "interval": interval,
        "adjust": adjust,
        "data_version": require_data_version(settings),
        "columns": columns,
    }
    return cached(request, dumps(document))


@router.get("/chips/{symbol}", response_model=ChipsResponse, responses={**NOT_MODIFIED, **errors(404, 422, 503)})
def get_chips(
    request: Request,
    settings: AppSettings,
    symbol: SymbolPath,
    kind: ChipsKind,
    start: DateQuery = None,
    end: DateQuery = None,
) -> Response:
    """三大法人或融資融券，單位股。"""
    check_range(start, end)
    names = chip_columns(kind)
    frame = read_symbol(settings, kind, symbol, names)
    if frame.is_empty() and read_symbol(settings, "daily", symbol, ("date",)).is_empty():
        raise HTTPException(404, f"symbol {symbol} 不存在")
    frame = between(frame, start, end)
    columns = {"date": dates(frame["date"])}
    columns |= {name: shares(frame[name]) for name in names if name != "date"}
    document = {
        "schema_version": 1,
        "symbol": symbol,
        "kind": kind,
        "data_version": require_data_version(settings),
        "columns": columns,
    }
    return cached(request, dumps(document))
