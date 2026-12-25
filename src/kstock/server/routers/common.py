"""路由共用：參數型別與由 app 狀態取得的相依物件。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

import polars as pl
from fastapi import Depends, HTTPException, Path, Request, Response

from kstock.config.settings import Settings
from kstock.server.data import BAR_COLUMNS
from kstock.server.responses import Payload, ResponseCache, respond
from kstock.storage.market_read import MarketSnapshot, market_release, market_snapshot
from kstock.userstate.contract import IsoDate

SymbolPath = Annotated[str, Path(pattern=r"^[0-9]{4}[0-9A-Z]{0,2}$")]
DateQuery = IsoDate | None


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _cache(request: Request) -> ResponseCache:
    return request.app.state.cache


AppSettings = Annotated[Settings, Depends(_settings)]
Cache = Annotated[ResponseCache, Depends(_cache)]


def check_range(start: str | None, end: str | None) -> None:
    if start and end and start > end:
        raise HTTPException(422, "start 不得晚於 end")


def require(version: str | None) -> str:
    if version is None:
        raise HTTPException(503, "尚無日K資料")
    return version


def market_response(
    request: Request, settings: Settings, cache: ResponseCache, key: tuple, build: Callable[[MarketSnapshot], Payload]
) -> Response:
    """依資料版本快取的行情回應；`build` 在同一個時點的快照內執行。"""

    def read() -> tuple[str, Payload]:
        with market_snapshot(settings) as market:
            return require(market.data_version), build(market)

    return respond(request, cache.get("market", require(market_release(settings)), key, read))


def load_bars(request: Request, market: MarketSnapshot, symbol: str, adjust: str) -> pl.DataFrame:
    """全部歷史的日K（需要時套用注入的前復權）；查無標的回 404。"""
    bars = market.symbol("daily", symbol, BAR_COLUMNS)
    if bars.is_empty():
        raise HTTPException(404, f"symbol {symbol} 不存在")
    if adjust == "forward":
        bars = request.app.state.forward_adjuster(bars, market.symbol("adj_event", symbol))
    return bars
