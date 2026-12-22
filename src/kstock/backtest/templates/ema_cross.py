"""EMA 交叉：EMA(fast) > EMA(slow) 時持有；暖機期（任一為 null）空手。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock import indicators
from kstock.backtest.templates.base import Template


def signals(close: pl.Series, params: Mapping, contracts_dir: Path) -> list[int]:
    bars = pl.DataFrame({"close": close})
    fast = indicators.compute("ema", bars, {"n": params["fast"]}, contracts_dir=contracts_dir)["value"]
    slow = indicators.compute("ema", bars, {"n": params["slow"]}, contracts_dir=contracts_dir)["value"]
    return (fast > slow).fill_null(False).cast(pl.Int8).to_list()


TEMPLATE = Template(
    id="ema_cross",
    title="EMA 交叉",
    signals=signals,
    constraints=(("fast", "<", "slow"),),
    indicator_params={"fast": ("ema", "n"), "slow": ("ema", "n")},
)
