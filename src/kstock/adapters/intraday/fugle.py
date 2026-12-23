"""Fugle 行情 API 的歷史 15 分K（選配，需 `FUGLE_API_KEY`）。

依官方文件（2026-12-23 查閱 developer.fugle.tw「Historical Candles」；沒有金鑰，未實測）：

- 上市櫃分K 自 2023-05-23 起；一次查詢須小於 1 年；整段沒有資料回 404。
- `date` 是 K 棒開始的台北時間；沒有成交的時段沒有列；價格是原始價。
- 分K 的量單位是張，只含整股一般交易；13:30 收盤撮合自成一根，這裡併入 13:15 那根。
- 免費方案每分鐘 60 次，超過回 429。
"""

from __future__ import annotations

from datetime import date, datetime

import httpx
import polars as pl

from kstock.adapters.symbols import lot_shares
from kstock.config.settings import Settings
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import TAIPEI, NetworkError, RateLimited, UpstreamSchemaChanged

SOURCE = "fugle"
FIRST_DAY = date(2023, 5, 23)
BASE_URL = "https://api.fugle.tw/marketdata/v1.0/stock/historical/candles/"
_FIELDS = ("open", "high", "low", "close", "volume")


class InvalidKey(RuntimeError):
    """金鑰無效，或方案不含歷史分K；重試沒有用。"""


class FugleClient:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._http = client or httpx.Client(timeout=30.0)
        self._headers = {"X-API-KEY": settings.fugle_api_key}

    def candles(self, symbol: str, market: str, start: date, end: date) -> pl.DataFrame:
        """`bars_15m` 格式；區間內沒有資料時為空表。失敗丟分類例外，不重試。"""
        params = {
            "from": start.isoformat(), "to": end.isoformat(), "timeframe": "15", "sort": "asc", "fields": ",".join(_FIELDS),
        }
        try:
            response = self._http.get(BASE_URL + symbol, params=params, headers=self._headers)
        except httpx.TransportError as exc:
            raise NetworkError(f"fugle candles 連線失敗：{type(exc).__name__}") from exc
        status = response.status_code
        if status == 404:
            return pl.DataFrame(schema=TABLE_DTYPES["bars_15m"])
        if status in (401, 403):
            raise InvalidKey(f"Fugle 拒絕這把金鑰（HTTP {status}）：金鑰無效，或方案不含歷史分K")
        if status == 429:
            raise RateLimited("fugle candles 限流（HTTP 429）")
        if status >= 500:
            raise NetworkError(f"fugle candles 伺服器錯誤（HTTP {status}）")
        if status >= 400:
            raise UpstreamSchemaChanged(f"fugle candles 回 HTTP {status}，參數或端點可能已改版")
        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstreamSchemaChanged("fugle candles 回應不是 JSON") from exc
        return parse(payload, symbol, market)


def parse(payload: object, symbol: str, market: str) -> pl.DataFrame:
    schema = TABLE_DTYPES["bars_15m"]
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list) or payload.get("symbol") != symbol:
        raise UpstreamSchemaChanged("fugle candles 回應不是這一檔的 K 棒")
    if str(payload.get("timeframe", "15")) != "15":
        raise UpstreamSchemaChanged(f"fugle candles 週期不是 15 分：{payload.get('timeframe')}")
    lot = lot_shares(symbol)
    try:
        rows = [
            {
                "date": datetime.fromisoformat(item["date"]).astimezone(TAIPEI).replace(tzinfo=None),
                **{name: float(item[name]) for name in _FIELDS},
            }
            for item in payload["data"]
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamSchemaChanged(f"fugle candles 欄位不符：{type(exc).__name__}") from exc
    if not rows:
        return pl.DataFrame(schema=schema)

    minute = pl.col("date").dt.hour().cast(pl.Int32) * 60 + pl.col("date").dt.minute()
    frame = pl.DataFrame(rows).sort("date")
    if not frame.select((minute.is_between(540, 810) & (minute % 15 == 0)).all()).item():
        raise UpstreamSchemaChanged("fugle candles 出現交易時段以外的時間")
    closing = pl.when(minute == 810).then(pl.col("date").dt.offset_by("-15m")).otherwise(pl.col("date"))
    return (
        frame.with_columns(closing.alias("date"))
        .group_by("date", maintain_order=True)
        .agg(pl.first("open"), pl.max("high"), pl.min("low"), pl.last("close"), pl.sum("volume"))
        .select(
            pl.lit(symbol).alias("symbol"), pl.lit(market).alias("market"), "date", "open", "high", "low", "close",
            (pl.col("volume") * lot).round().alias("volume_shares"), pl.lit(None).alias("turnover_twd"),
            pl.lit(True).alias("complete"), pl.lit(SOURCE).alias("source"),
        )
        .cast(schema)
    )
