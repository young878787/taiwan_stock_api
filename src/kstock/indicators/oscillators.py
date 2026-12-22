"""震盪類指標：MACD、RSI（Wilder）、KD（台股慣例）、乖離率、威廉指標。介面同 averages。"""

from __future__ import annotations

import polars as pl

from kstock.indicators import kernels


def macd(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    x = inputs[params["source"]]
    dif = kernels.ema(x, params["fast"]) - kernels.ema(x, params["slow"])
    signal = kernels.ema(dif, params["signal"])
    return {"dif": dif, "signal": signal, "hist": dif - signal}


def rsi(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    n = params["n"]
    delta = inputs[params["source"]].diff()
    gain = pl.lit(kernels.seeded_ewm(delta.clip(lower_bound=0.0), n, 1.0 / n))
    loss = pl.lit(kernels.seeded_ewm((-delta).clip(lower_bound=0.0), n, 1.0 / n))
    value = (
        pl.when(loss.is_null())
        .then(None)
        .when(loss == 0.0)
        .then(pl.when(gain > 0.0).then(100.0).otherwise(50.0))
        .otherwise(100.0 - 100.0 / (1.0 + gain / loss))
    )
    return {"value": pl.select(value).to_series()}


def kd(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    n = params["n"]
    close = pl.lit(inputs["close"])
    highest = pl.lit(inputs["high"].rolling_max(n))
    lowest = pl.lit(inputs["low"].rolling_min(n))
    # 暖機期 highest／lowest 為 null，比較結果也是 null，落到 otherwise 後仍是 null
    rsv = pl.select(
        pl.when(highest == lowest).then(50.0).otherwise((close - lowest) / (highest - lowest) * 100.0)
    ).to_series()
    size = len(rsv)
    if size < n:
        return {"k": kernels.nulls(size), "d": kernels.nulls(size)}
    # K、D 的前值固定為 50（不是以首個 RSV 當種子）
    k = kernels.recursive(50.0, rsv.slice(n - 1), 1.0 / params["k_smooth"]).slice(1)
    d = kernels.recursive(50.0, k, 1.0 / params["d_smooth"]).slice(1)
    head = kernels.nulls(n - 1)
    return {"k": pl.concat([head, k]), "d": pl.concat([head, d])}


def bias(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    x = inputs[params["source"]]
    mean = x.rolling_mean(params["n"])
    return {"value": (x - mean) / mean * 100.0}


def wr(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    n = params["n"]
    close = pl.lit(inputs["close"])
    highest = pl.lit(inputs["high"].rolling_max(n))
    lowest = pl.lit(inputs["low"].rolling_min(n))
    value = pl.when(highest == lowest).then(-50.0).otherwise((close - highest) / (highest - lowest) * 100.0)
    return {"value": pl.select(value).to_series()}
