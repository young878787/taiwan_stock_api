"""籌碼：法人買賣超與融資融券，供過濾與排名使用。都在當日傍晚公布，最早次日成交。"""

from __future__ import annotations

import numpy as np

from kstock.backtest.blocks import kernels
from kstock.backtest.blocks.base import Choice, Float, Int, block

_WHO = Choice(
    "foreign_trust", "法人",
    {"foreign_trust": "外資＋投信", "foreign": "外資", "trust": "投信", "dealer": "自營商", "all": "三大法人合計"},
)
_NET = {
    "foreign_trust": ("foreign_net", "trust_net"),
    "foreign": ("foreign_net",),
    "trust": ("trust_net",),
    "dealer": ("dealer_net",),
    "all": ("foreign_net", "trust_net", "dealer_net"),
}
_FIELDS = ("foreign_net", "trust_net", "dealer_net", "volume")


def _bought(data, who: str) -> np.ndarray:
    return sum(data[name] for name in _NET[who])


def _share(data, p) -> np.ndarray:
    """期間買超股數 ÷ 期間成交股數。"""
    traded = kernels.total(data["volume"], p["days"])
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(traded > 0, kernels.total(_bought(data, p["who"]), p["days"]) / traded, np.nan)


@block(
    id="inst_net_buy", kind="filter", title="法人買超占成交量",
    description="近幾日法人買超股數占同期成交股數的比例達到門檻。",
    fields=_FIELDS,
    params={
        "days": Int(1, 60, 5, "天數"),
        "min_ratio": Float(0, 1, 0.05, "最低比例", step=0.01, unit="percent"),
        "who": _WHO,
    },
)
def inst_net_buy(data, p):
    return _share(data, p) >= p["min_ratio"]


@block(
    id="inst_buy_streak", kind="filter", title="法人連續買超",
    description="法人連續買超達到指定天數。",
    fields=_FIELDS[:3], params={"days": Int(1, 30, 3, "連續天數"), "who": _WHO},
)
def inst_buy_streak(data, p):
    return kernels.streak(_bought(data, p["who"])) >= p["days"]


@block(
    id="margin_change", kind="filter", title="融資融券增減",
    description="餘額在期間內減少或增加達到門檻；不能融資融券的股票不成立。除權息、股東會前的融券強制回補也會算成減少。",
    fields=("margin_balance", "short_balance"),
    params={
        "days": Int(1, 60, 5, "天數"),
        "side": Choice("margin_balance", "餘額", {"margin_balance": "融資", "short_balance": "融券"}),
        "direction": Choice("down", "方向", {"down": "減少", "up": "增加"}),
        "pct": Float(0, 5, 0.05, "幅度", step=0.01, unit="percent"),
    },
)
def margin_change(data, p):
    balance = data[p["side"]]
    before = kernels.lag(balance, p["days"])
    with np.errstate(divide="ignore", invalid="ignore"):
        change = np.where(before > 0, balance / before - 1.0, np.nan)
    return change <= -p["pct"] if p["direction"] == "down" else change >= p["pct"]


@block(
    id="inst_strength", kind="ranking", title="法人買超強度",
    description="近幾日法人買超股數占同期成交股數的比例。",
    fields=_FIELDS, params={"days": Int(1, 60, 5, "天數"), "who": _WHO},
)
def inst_strength(data, p):
    return _share(data, p)
