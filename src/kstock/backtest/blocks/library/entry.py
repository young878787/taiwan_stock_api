"""進場：回傳條件是否成立中。「反向訊號」出場就是這個條件不再成立。"""

from __future__ import annotations

import numpy as np

from kstock.backtest.blocks import kernels
from kstock.backtest.blocks.base import Choice, Float, Int, block

_FAST_SLOW = (("fast", "slow"),)


@block(
    id="ema_cross", kind="entry", title="EMA 交叉", description="快線在慢線之上。",
    fields=("close",), ordered=_FAST_SLOW,
    params={"fast": Int(1, 500, 12, "快線根數"), "slow": Int(1, 500, 26, "慢線根數")},
)
def ema_cross(data, p):
    return kernels.ema(data["close"], p["fast"]) > kernels.ema(data["close"], p["slow"])


@block(
    id="macd_cross", kind="entry", title="MACD", description="DIF 在訊號線之上，或 DIF 在 0 之上。",
    fields=("close",), ordered=_FAST_SLOW,
    params={
        "fast": Int(1, 500, 12, "快線根數"),
        "slow": Int(1, 500, 26, "慢線根數"),
        "signal": Int(1, 500, 9, "訊號線根數"),
        "rule": Choice("dif_above_signal", "條件", {"dif_above_signal": "DIF 高於訊號線", "dif_above_zero": "DIF 高於 0"}),
    },
)
def macd_cross(data, p):
    dif = kernels.ema(data["close"], p["fast"]) - kernels.ema(data["close"], p["slow"])
    return dif > (kernels.ema(dif, p["signal"]) if p["rule"] == "dif_above_signal" else 0.0)


@block(
    id="rsi_band", kind="entry", title="RSI 區間",
    description="RSI 由下往上穿越買進值後成立，直到由下往上穿越賣出值。",
    fields=("close",), ordered=(("buy_below", "sell_above"),),
    params={
        "n": Int(1, 200, 14, "RSI 根數"),
        "buy_below": Float(1, 99, 30, "買進值", step=1),
        "sell_above": Float(1, 99, 70, "賣出值", step=1),
    },
)
def rsi_band(data, p):
    value = kernels.rsi(data["close"], p["n"])
    before = kernels.lag(value, 1)

    def crossed(level):
        return (before <= level) & (value > level)

    return kernels.latch(crossed(p["buy_below"]), crossed(p["sell_above"]))


@block(
    id="breakout", kind="entry", title="通道突破",
    description="收盤高於前一段期間的最高收盤後成立，直到低於前一段期間的最低收盤（都不含當根）。",
    fields=("close",), params={"entry_n": Int(1, 500, 20, "突破根數"), "exit_n": Int(1, 500, 10, "跌破根數")},
)
def breakout(data, p):
    close = data["close"]
    before = kernels.lag(close, 1)
    return kernels.latch(close > kernels.highest(before, p["entry_n"]), close < kernels.lowest(before, p["exit_n"]))


@block(
    id="ma_bull", kind="entry", title="均線多頭排列", description="短期均線高於中期、中期高於長期。",
    fields=("close",), ordered=(("short", "mid"), ("mid", "long")),
    params={"short": Int(1, 500, 5, "短期根數"), "mid": Int(1, 500, 20, "中期根數"), "long": Int(1, 500, 60, "長期根數")},
)
def ma_bull(data, p):
    short, mid, long = (kernels.mean(data["close"], p[name]) for name in ("short", "mid", "long"))
    return (short > mid) & (mid > long)


@block(
    id="always", kind="entry", title="一律成立",
    description="不看技術面，只靠宇宙、過濾與排名決定買什麼；適合定期換股的因子策略。",
    fields=("close",),
)
def always(data, p):
    return ~np.isnan(data["close"])
