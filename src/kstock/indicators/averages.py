"""均線類指標：SMA、EMA、布林通道、成交量均線。

每個函式收「欄名 → 無缺值的 Float64 序列」與已驗證的完整參數，回傳「輸出名 → 等長序列」。
"""

from __future__ import annotations

import polars as pl

from kstock.indicators import kernels


def sma(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    return {"value": inputs[params["source"]].rolling_mean(params["n"])}


def ema(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    return {"value": kernels.ema(inputs[params["source"]], params["n"])}


def boll(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    """母體標準差（ddof=0）；平盤段是否歸零由 tests/indicators 的長序列比對把關。"""
    x, n = inputs[params["source"]], params["n"]
    mid = x.rolling_mean(n)
    band = params["k"] * x.rolling_std(n, ddof=0)
    return {"mid": mid, "upper": mid + band, "lower": mid - band}


def vol_ma(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    volume = inputs["volume_shares"]
    return {"ma_short": volume.rolling_mean(params["short"]), "ma_long": volume.rolling_mean(params["long"])}
