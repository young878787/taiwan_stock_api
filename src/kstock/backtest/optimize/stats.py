"""過度配適的檢定：折減後 Sharpe 與參數穩定度。"""

from __future__ import annotations

import math
from statistics import NormalDist, median, variance
from typing import Any

import numpy as np

from kstock.backtest.sim.metrics import TRADING_DAYS

SIGNIFICANT = 0.95
_EULER = 0.5772156649015329
_KEEP = 0.5  # 相鄰參數的中位數不到最佳值的一半，或為負，就警告


def expected_best(count: int, deviation: float) -> float:
    """`count` 組都沒有真本事時，最好一組 Sharpe 的期望值；`deviation` 是各組 Sharpe 的標準差。"""
    normal = NormalDist()
    return deviation * ((1 - _EULER) * normal.inv_cdf(1 - 1 / count) + _EULER * normal.inv_cdf(1 - 1 / (count * math.e)))


def exceed_probability(observed: float, threshold: float, days: int, skew: float, kurtosis: float) -> float:
    """真實 Sharpe 高於門檻的機率（Probabilistic Sharpe Ratio）。Sharpe 都是每日值，`kurtosis` 常態為 3。"""
    scale = 1 - skew * observed + (kurtosis - 1) / 4 * observed**2
    return NormalDist().cdf((observed - threshold) * math.sqrt(days - 1) / math.sqrt(scale)) if scale > 0 else 0.0


def deflated_sharpe(returns: np.ndarray, sharpes: list[float]) -> dict[str, Any] | None:
    """Bailey 與 López de Prado（2014）的 Deflated Sharpe Ratio。

    `returns`：最佳組合在搜尋期的日報酬；`sharpes`：每一組的年化 Sharpe。
    先算「全部組合都沒有真本事時，最好的一組預期會有多高」，再問實際值超過它的機率；
    分母用報酬的偏態與峰態修正。每一組都當成獨立試驗，參數相近時偏保守。
    """
    count, spread = len(sharpes), float(returns.std(ddof=1)) if returns.size > 2 else 0.0
    if count < 2 or not spread > 0:
        return None
    yearly = math.sqrt(TRADING_DAYS)
    observed = float(returns.mean()) / spread
    expected = expected_best(count, math.sqrt(variance(sharpes)) / yearly)
    z = (returns - returns.mean()) / returns.std()
    probability = exceed_probability(observed, expected, returns.size, float((z**3).mean()), float((z**4).mean()))
    return {
        "trials": count,
        "observed": observed * yearly,
        "expected_max": expected * yearly,
        "probability": probability,
        "significant": probability >= SIGNIFICANT,
    }


def neighbours(point: tuple[int, ...], other: tuple[int, ...], ordered: list[bool]) -> bool:
    """每個數值軸最多差一格、選項軸相同，而且不是同一點。"""
    return point != other and all(
        abs(a - b) <= 1 if numeric else a == b for a, b, numeric in zip(point, other, ordered, strict=True)
    )


def stability(best: float, around: list[float]) -> dict[str, Any]:
    """最佳點四周的表現；四周很差代表最佳值多半是碰巧。"""
    middle = median(around) if around else None
    return {
        "best": best,
        "neighbor_median": middle,
        "neighbors": len(around),
        "warning": middle is not None and (middle < 0 or middle < best * _KEEP),
    }
