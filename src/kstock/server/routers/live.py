"""分K 與盤中行情。盤中行情只供看盤：不寫正本、不進回測；限家中登入的成員使用，不得公開轉送。"""

from __future__ import annotations

from typing import Annotated

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request, Response

from kstock.live.bars import Bar
from kstock.server.auth.router import CurrentUser
from kstock.server.data import INTRADAY_COLUMNS, between, intraday_columns
from kstock.server.models import IntradayBarsResponse, LiveFocusRequest, LiveQuotesResponse
from kstock.server.responses import NOT_MODIFIED, cached, dumps, errors, uncached
from kstock.server.routers.common import AppSettings, DateQuery, SymbolPath, check_range, require
from kstock.storage.market_read import market_snapshot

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
    with market_snapshot(settings) as market:
        frame = market.symbol("bars_15m", symbol, INTRADAY_COLUMNS)
        if frame.is_empty() and not market.exists(symbol):
            raise HTTPException(404, f"symbol {symbol} 不存在")
    live = request.app.state.live
    today = _unsettled(frame, [] if live is None else live.today(symbol))
    columns = intraday_columns(between(pl.concat([frame, today]), start, end))
    live_date = None if today.is_empty() else today["date"][0].date().isoformat()
    document = {
        "schema_version": 1,
        "symbol": symbol,
        "interval": "15m",
        "data_version": require(market.data_version),
        "live_date": live_date if live_date is not None and columns["time"] and columns["time"][-1][:10] == live_date else None,
        "columns": columns,
    }
    return cached(request, dumps(document))


def _unsettled(frame: pl.DataFrame, bars: list[Bar]) -> pl.DataFrame:
    """記憶體中的當日 K 棒；正本已有當日資料（收盤核對後入庫）時以正本為準。"""
    if bars and not frame.is_empty() and frame["date"][-1].date() >= bars[0].time.date():
        bars = []
    rows = [(b.time, b.open, b.high, b.low, b.close, b.volume_shares, b.complete) for b in bars]
    return pl.DataFrame(rows, schema=frame.schema, orient="row")


@router.get("/live/quotes", response_model=LiveQuotesResponse, responses=errors(422))
def get_live_quotes(
    request: Request,
    symbols: Annotated[str, Query(pattern=_SYMBOLS, description=f"逗號分隔的代碼，最多 {_MAX_SYMBOLS} 檔")],
) -> Response:
    """目前的盤中行情與連線狀態；之後的變動由 SSE 的 `quote` 事件推送。"""
    live = request.app.state.live
    return uncached(_OFF if live is None else live.document(symbols.split(",")))


@router.post("/live/focus", response_model=LiveQuotesResponse, responses=errors(413, 415, 422))
def post_live_focus(request: Request, user: CurrentUser, body: LiveFocusRequest) -> Response:
    """回報這個頁面正在看的標的與自選清單，並回傳這一檔目前的行情；不直接觸發對來源的查詢。"""
    live = request.app.state.live
    if live is None:
        return uncached(_OFF)
    live.focus(user.id, body.client_id, body.symbol, body.watchlist_id)
    return uncached(live.document([body.symbol]))
