"""RSI 區間（有狀態）：RSI 由下往上穿越 buy_below 進場，由下往上穿越 sell_above 出場。

「由下往上穿越 L」＝前一根 ≤ L 且本根 > L；任一根為暖機 null 時不算穿越。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock import indicators
from kstock.backtest.templates.base import Template, latch


def _cross_up(values: pl.Series, level: float) -> list[bool]:
    return ((values.shift(1) <= level) & (values > level)).fill_null(False).to_list()


def signals(close: pl.Series, params: Mapping, contracts_dir: Path) -> list[int]:
    bars = pl.DataFrame({"close": close})
    rsi = indicators.compute("rsi", bars, {"n": params["n"]}, contracts_dir=contracts_dir)["value"]
    return latch(_cross_up(rsi, params["buy_below"]), _cross_up(rsi, params["sell_above"]))


TEMPLATE = Template(
    id="rsi_band",
    title="RSI 區間",
    signals=signals,
    constraints=(("buy_below", "<", "sell_above"),),
    indicator_params={"n": ("rsi", "n")},
)
