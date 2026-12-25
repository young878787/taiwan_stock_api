"""行情列 → 欄式回應：欄位選擇、日期區間與數值轉換。"""

from __future__ import annotations

from datetime import date

import polars as pl

from kstock.models.schema import table_columns

BAR_COLUMNS = ("date", "open", "high", "low", "close", "volume_shares", "turnover_twd")
INTRADAY_COLUMNS = ("date", "open", "high", "low", "close", "volume_shares", "complete")


def chip_columns(table: str) -> tuple[str, ...]:
    return tuple(c for c in table_columns(table) if c not in ("symbol", "source"))


def between(frame: pl.DataFrame, start: str | None, end: str | None) -> pl.DataFrame:
    """含頭尾；分K 的時間欄以所屬日期比較。"""
    day = pl.col("date").cast(pl.Date)
    if start:
        frame = frame.filter(day >= date.fromisoformat(start))
    if end:
        frame = frame.filter(day <= date.fromisoformat(end))
    return frame


def intraday_columns(frame: pl.DataFrame) -> dict[str, list]:
    """bars_15m 的列 → 契約 `bars_intraday` 的 columns。"""
    columns = {"time": frame["date"].dt.strftime("%Y-%m-%dT%H:%M").to_list()}
    return columns | {name: frame[name].to_list() for name in INTRADAY_COLUMNS[1:]}


def numbers(series: pl.Series) -> list[float | None]:
    """JSON 不能表示 NaN／Infinity，一律當缺值。"""
    if series.dtype.is_float():
        series = series.set(~series.is_finite(), None)
    return series.to_list()


def shares(series: pl.Series) -> list[int | None]:
    """籌碼量值在正本是浮點數，單位為股，契約為整數。"""
    return series.cast(pl.Float64).round(0).cast(pl.Int64, strict=False).to_list()


def dates(series: pl.Series) -> list[str]:
    return series.dt.strftime("%Y-%m-%d").to_list()
