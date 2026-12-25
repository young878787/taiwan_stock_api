"""量、價與市值：過濾與排名。天數都是交易日，不隨策略週期改變。"""

from __future__ import annotations

import numpy as np

from kstock.backtest.blocks import kernels
from kstock.backtest.blocks.base import Float, Int, block

_YI = 1e8  # 億元


def _ratio(now: np.ndarray, before: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(before > 0, now / before, np.nan)


# ---------------------------------------------------------------- 過濾


@block(
    id="volume_surge", kind="filter", title="成交量放大",
    description="當日成交量達到前一段期間平均的倍數（平均不含當日）。",
    fields=("volume",),
    params={"days": Int(1, 250, 20, "平均天數"), "ratio": Float(0.1, 50, 1.5, "倍數", step=0.1, unit="倍")},
)
def volume_surge(data, p):
    volume = data["volume"]
    return _ratio(volume, kernels.lag(kernels.mean(volume, p["days"]), 1)) >= p["ratio"]


@block(
    id="min_turnover", kind="filter", title="最低成交金額",
    description="近一段期間平均每日成交金額達到門檻，排除流動性太低的股票。",
    fields=("turnover",),
    params={
        "days": Int(1, 250, 20, "平均天數"),
        "amount": Float(0, 1e11, 50_000_000, "平均成交金額", step=10_000_000, unit="元"),
    },
)
def min_turnover(data, p):
    return kernels.mean(data["turnover"], p["days"]) >= p["amount"]


@block(
    id="mcap_range", kind="filter", title="市值區間",
    description="市值介於上下限之間，用早於當日的最近一次快照。",
    fields=("market_cap",), ordered=(("low", "high"),),
    params={
        "low": Float(0, 1_000_000, 100, "下限", step=10, unit="億元"),
        "high": Float(1, 10_000_000, 1_000_000, "上限", step=10, unit="億元"),
    },
)
def mcap_range(data, p):
    size = data["market_cap"] / _YI
    return (size >= p["low"]) & (size <= p["high"])


# ---------------------------------------------------------------- 排名


@block(
    id="momentum", kind="ranking", title="動能", description="近一段期間的含息報酬率。",
    fields=("close",), params={"days": Int(1, 500, 60, "天數", step=5)},
)
def momentum(data, p):
    return _ratio(data["close"], kernels.lag(data["close"], p["days"]))


@block(
    id="volume_change", kind="ranking", title="量能變化",
    description="近一段期間平均成交量，相對於再往前同樣長度期間的變化。",
    fields=("volume",), params={"days": Int(1, 120, 5, "天數")},
)
def volume_change(data, p):
    average = kernels.mean(data["volume"], p["days"])
    return _ratio(average, kernels.lag(average, p["days"]))


@block(id="mcap", kind="ranking", title="市值", description="早於當日的最近一次市值快照。", fields=("market_cap",))
def mcap(data, p):
    return data["market_cap"]


@block(
    id="bias", kind="ranking", title="乖離", description="收盤價相對於均線的偏離程度；由低到高為買超跌。",
    fields=("close",), params={"days": Int(2, 250, 20, "均線天數")},
)
def bias(data, p):
    return _ratio(data["close"], kernels.mean(data["close"], p["days"]))
