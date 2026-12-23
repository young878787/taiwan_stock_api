"""分K 與盤中行情。盤中行情只供看盤：不寫正本、不進回測；限單人自用，不得公開轉送。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response

from kstock.server.data import INTRADAY_COLUMNS, between, intraday_columns, read_symbol
from kstock.server.models import IntradayBarsResponse, LiveFocusRequest, LiveQuotesResponse
from kstock.server.responses import NOT_MODIFIED, cached, dumps, errors, uncached
from kstock.server.routers.common import AppSettings, DateQuery, SymbolPath, check_range, require_data_version

router = APIRouter(prefix="/api/v2", tags=["live"])

_MAX_SYMBOLS = 500  # 同自選清單上限；沒有盤中行情的代碼直接略過
_SYMBOLS = rf"^[0-9]{{4}}[0-9A-Z]{{0,2}}(,[0-9]{{4}}[0-9A-Z]{{0,2}}){{0,{_MAX_SYMBOLS - 1}}}$"
_OFF = {
    "schema_version": 1,
    "status": {"state": "off", "reason": None, "as_of": None, "delay_s": None},
    "quotes": [],
}


@router.get(
    "/bars/{symbol}/intraday",
    response_model=IntradayBarsResponse,
    responses={**NOT_MODIFIED, **errors(404, 422, 503)},
)
def get_intraday_bars(
    request: Request, settings: AppSettings, symbol: SymbolPath, start: DateQuery = None, end: DateQuery = None
) -> Response:
    """15 分K（原始價）。還沒有累積到資料的標的回空欄位，不是 404。"""
    check_range(start, end)
    frame = read_symbol(settings, "bars_15m", symbol, INTRADAY_COLUMNS)
    if frame.is_empty() and read_symbol(settings, "daily", symbol, ("date",)).is_empty():
        raise HTTPException(404, f"symbol {symbol} 不存在")
    document = {
        "schema_version": 1,
        "symbol": symbol,
        "interval": "15m",
        "data_version": require_data_version(settings),
        "live_date": None,
        "columns": intraday_columns(between(frame, start, end)),
    }
    return cached(request, dumps(document))


@router.get("/live/quotes", response_model=LiveQuotesResponse, responses=errors(422))
def get_live_quotes(
    request: Request,
    symbols: Annotated[str, Query(pattern=_SYMBOLS, description=f"逗號分隔的代碼，最多 {_MAX_SYMBOLS} 檔")],
) -> Response:
    """目前的盤中行情與連線狀態；之後的變動由 SSE 的 `quote` 事件推送。"""
    live = request.app.state.live
    return uncached(_OFF if live is None else live.document(symbols.split(",")))


@router.post("/live/focus", response_model=LiveQuotesResponse, responses=errors(413, 415, 422))
def post_live_focus(request: Request, body: LiveFocusRequest) -> Response:
    """回報正在看的標的（優先查詢），並回傳這一檔目前的行情。"""
    live = request.app.state.live
    if live is None:
        return uncached(_OFF)
    live.focus(body.client_id, body.symbol)
    return uncached(live.document([body.symbol]))
