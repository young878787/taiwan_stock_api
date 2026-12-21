"""指標共用的 Polars 序列運算。"""

from __future__ import annotations

import polars as pl


def nulls(size: int) -> pl.Series:
    return pl.repeat(None, size, dtype=pl.Float64, eager=True)


def recursive(seed: float, values: pl.Series, alpha: float) -> pl.Series:
    """y₀ = seed、y_i = α·values[i−1] + (1−α)·y_{i−1}；回傳長度為 len(values)+1。"""
    chain = pl.concat([pl.Series(values.name, [seed], dtype=pl.Float64), values])
    return chain.ewm_mean(alpha=alpha, adjust=False)


def seeded_ewm(series: pl.Series, n: int, alpha: float) -> pl.Series:
    """以第一段 n 個有值的 SMA 為種子的指數平滑；series 只允許開頭有 null。"""
    start = series.null_count()
    if len(series) - start < n:
        return nulls(len(series))
    seed_at = start + n - 1
    seed = series.slice(start, n).mean()
    return pl.concat([nulls(seed_at), recursive(seed, series.slice(seed_at + 1), alpha)])


def ema(series: pl.Series, n: int) -> pl.Series:
    """EMA：α = 2/(n+1)，SMA 種子。"""
    return seeded_ewm(series, n, 2.0 / (n + 1))
