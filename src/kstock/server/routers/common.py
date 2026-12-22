"""路由共用：參數型別與由 app 狀態取得的相依物件。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request

from kstock.config.settings import Settings
from kstock.server.data import BAR_COLUMNS, adjust_events, data_version, read_symbol
from kstock.userstate.contract import IsoDate

SymbolPath = Annotated[str, Path(pattern=r"^[0-9]{4}[0-9A-Z]{0,2}$")]
DateQuery = IsoDate | None


def _settings(request: Request) -> Settings:
    return request.app.state.settings


AppSettings = Annotated[Settings, Depends(_settings)]


def check_range(start: str | None, end: str | None) -> None:
    if start and end and start > end:
        raise HTTPException(422, "start 不得晚於 end")


def require_data_version(settings: Settings) -> str:
    version = data_version(settings)
    if version is None:
        raise HTTPException(503, "尚無日K資料")
    return version


def load_bars(request: Request, settings: Settings, symbol: str, adjust: str):
    """全部歷史的日K（需要時套用注入的前復權）；查無標的回 404。"""
    bars = read_symbol(settings, "daily", symbol, BAR_COLUMNS)
    if bars.is_empty():
        raise HTTPException(404, f"symbol {symbol} 不存在")
    if adjust == "forward":
        bars = request.app.state.forward_adjuster(bars, adjust_events(settings, symbol))
    return bars
