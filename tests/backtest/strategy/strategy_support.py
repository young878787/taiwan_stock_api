"""策略介面與 `kbt` 測試共用：寫策略檔、合成市場、與內建進場積木等價的類別。"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
CONTRACTS = REPO / "contracts"
sys.path.insert(0, str(REPO / "tests/backtest/portfolio"))

from portfolio_market import DAYS, SYMBOLS, seed_everything, sessions  # noqa: E402, F401
from portfolio_support import make_settings, seed_market  # noqa: E402, F401

from kstock.backtest.strategy.convert import Converted  # noqa: E402
from kstock.backtest.strategy.guard import Inspection, inspect_strategy  # noqa: E402
from kstock.backtest.strategy.loader import Definition, load  # noqa: E402

HEADER = "import numpy as np\nfrom kstock.backtest.strategy import Choice, Float, Int, Strategy, ta\n\n\n"
ALL = {"block": "all_common", "params": {}}

# 內建的 6 個進場積木，各寫成等價的類別（V1）
TWINS: dict[str, tuple[str, dict]] = {
    "ema_cross": (
        """
        class Twin(Strategy):
            fast = Int(3, low=2, high=5)
            slow = Int(8, low=4, high=12, step=4)
            ordered = [("fast", "slow")]

            def entry(self, data):
                return ta.ema(data["close"], self.fast) > ta.ema(data["close"], self.slow)
        """,
        {"fast": [2, 3, 4, 5], "slow": [4, 8, 12]},
    ),
    "macd_cross": (
        """
        class Twin(Strategy):
            fast = Int(3, low=2, high=4)
            slow = Int(8, low=6, high=10, step=2)
            signal = Int(3, low=1, high=9)
            rule = Choice("dif_above_signal", ["dif_above_signal", "dif_above_zero"])
            ordered = [("fast", "slow")]

            def entry(self, data):
                dif = ta.ema(data["close"], self.fast) - ta.ema(data["close"], self.slow)
                return dif > (ta.ema(dif, self.signal) if self.rule == "dif_above_signal" else 0.0)
        """,
        {"fast": [2, 3, 4], "rule": ["dif_above_signal", "dif_above_zero"]},
    ),
    "rsi_band": (
        """
        class Twin(Strategy):
            n = Int(5, low=3, high=7, step=2)
            buy_below = Float(40.0, low=30, high=50, step=10)
            sell_above = Float(60.0, low=50, high=70, step=10)
            ordered = [("buy_below", "sell_above")]

            def entry(self, data):
                value = ta.rsi(data["close"], self.n)
                before = ta.lag(value, 1)
                return ta.latch((before <= self.buy_below) & (value > self.buy_below), (before <= self.sell_above) & (value > self.sell_above))
        """,
        {"buy_below": [30.0, 40.0, 50.0], "sell_above": [50.0, 60.0, 70.0]},
    ),
    "breakout": (
        """
        class Twin(Strategy):
            entry_n = Int(8, low=4, high=12, step=4)
            exit_n = Int(4, low=2, high=6, step=2)

            def entry(self, data):
                close, before = data["close"], ta.lag(data["close"], 1)
                return ta.latch(close > ta.highest(before, self.entry_n), close < ta.lowest(before, self.exit_n))
        """,
        {"entry_n": [4, 8, 12], "exit_n": [2, 4, 6]},
    ),
    "ma_bull": (
        """
        class Twin(Strategy):
            short = Int(2, low=1, high=4)
            mid = Int(4, low=3, high=6)
            long = Int(8, low=8, high=12, step=2)
            ordered = [("short", "mid"), ("mid", "long")]

            def entry(self, data):
                short, mid, long = (ta.mean(data["close"], n) for n in (self.short, self.mid, self.long))
                return (short > mid) & (mid > long)
        """,
        {"short": [1, 2, 3, 4], "long": [8, 10, 12]},
    ),
    "always": (
        """
        class Twin(Strategy):
            def entry(self, data):
                return ~np.isnan(data["close"])
        """,
        {},
    ),
}


def write_strategy(folder: Path, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "strategy.py"
    path.write_text(HEADER + textwrap.dedent(body).strip() + "\n", encoding="utf-8")
    return path


def loaded(folder: Path, body: str) -> Definition:
    return load(write_strategy(folder, body))


def entry_only(expression: str, extra: str = "") -> str:
    """只有一行進場條件的策略。"""
    return f"class S(Strategy):\n    {extra or 'pass'}\n\n    def entry(self, data):\n        return {expression}\n"


def inspected(definition: Definition, evaluator, universe: dict = ALL, **values) -> tuple[Converted, Inspection]:
    converted = Converted(definition, universe)
    defaults = {name: param.default for name, param in definition.params.items()}
    last = len(evaluator.panel.days) - 1
    return converted, inspect_strategy(converted, evaluator, universe, defaults | values, (0, last))
