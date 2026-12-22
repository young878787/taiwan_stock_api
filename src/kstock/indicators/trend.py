"""以真實波幅為基礎的指標：ATR、DMI。介面同 averages。"""

from __future__ import annotations

import polars as pl

from kstock.indicators import kernels


def _true_range(inputs: dict[str, pl.Series]) -> pl.Series:
    """首根沒有昨收：max_horizontal 忽略 null，剩下高−低。"""
    high, low, previous = pl.lit(inputs["high"]), pl.lit(inputs["low"]), pl.lit(inputs["close"].shift(1))
    value = pl.max_horizontal(high - low, (high - previous).abs(), (low - previous).abs())
    return pl.select(value).to_series()


def _wilder(series: pl.Series, n: int) -> pl.Series:
    return kernels.seeded_ewm(series, n, 1.0 / n)


def atr(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    n = params["n"]
    tr = _true_range(inputs)
    return {"value": tr.rolling_mean(n) if params["smooth"] == "sma" else _wilder(tr, n)}


def _percent_of(part: pl.Series, whole: pl.Series) -> pl.Series:
    """part / whole × 100；分母為 0 時取 0，null 照傳。"""
    p, w = pl.lit(part), pl.lit(whole)
    return pl.select(pl.when(w == 0.0).then(0.0).otherwise(p / w * 100.0)).to_series()


def dmi(inputs: dict[str, pl.Series], params: dict) -> dict[str, pl.Series]:
    n = params["n"]
    size = len(inputs["close"])
    if size <= n:
        return {name: kernels.nulls(size) for name in ("plus_di", "minus_di", "adx")}
    up, down = pl.lit(inputs["high"].diff()), pl.lit(-inputs["low"].diff())
    moves = pl.select(
        plus=pl.when((up > down) & (up > 0.0)).then(up).otherwise(0.0),
        minus=pl.when((down > up) & (down > 0.0)).then(down).otherwise(0.0),
        tr=pl.lit(_true_range(inputs)),
    ).slice(1)  # 首根沒有前一根，不參與平滑
    plus, minus, tr = (pl.concat([kernels.nulls(1), _wilder(moves[name], n)]) for name in ("plus", "minus", "tr"))
    plus_di, minus_di = _percent_of(plus, tr), _percent_of(minus, tr)
    dx = _percent_of((plus_di - minus_di).abs(), plus_di + minus_di)
    return {"plus_di": plus_di, "minus_di": minus_di, "adx": _wilder(dx, params["adx_smooth"])}
