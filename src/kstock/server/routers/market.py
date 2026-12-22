"""標的清單、meta、多檔行情、任意區間日K、籌碼。"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response

from kstock.serving import encode_kbr1, latest_quotes, load_symbols
from kstock.serving.layout import meta_path, symbols_path
from kstock.server.data import BAR_COLUMNS, between, chip_columns, dates, numbers, read_symbol, shares
from kstock.server.models import (
    Adjust,
    BarsResponse,
    ChipsKind,
    ChipsResponse,
    QuotesResponse,
    SymbolListResponse,
    SymbolMeta,
)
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
_MAX_QUOTES = 500  # 同自選清單上限：一份清單一次查完
_SYMBOLS = rf"^[0-9]{{4}}[0-9A-Z]{{0,2}}(,[0-9]{{4}}[0-9A-Z]{{0,2}}){{0,{_MAX_QUOTES - 1}}}$"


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


@router.get("/quotes", response_model=QuotesResponse, responses={**NOT_MODIFIED, **errors(422, 503)})
def get_quotes(
    request: Request,
    settings: AppSettings,
    symbols: Annotated[str, Query(pattern=_SYMBOLS, description=f"逗號分隔的代碼，最多 {_MAX_QUOTES} 檔")],
) -> Response:
    """多檔最後交易日的收盤行情；查無的代碼列在 `missing`，不影響其他檔。"""
    listing = load_symbols(settings.serve_dir)
    if listing is None:
        raise HTTPException(503, _NOT_BUILT)
    quotes, missing = latest_quotes(settings.serve_dir, dict.fromkeys(symbols.split(",")))
    document = {
        "schema_version": 1,
        "data_version": listing["data_version"],
        "quotes": quotes,
        "missing": missing,
    }
    return cached(request, dumps(document))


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
