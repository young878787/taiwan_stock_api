"""MACD 交叉：dif > signal（或 dif > 0）時持有；暖機期空手。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock import indicators
from kstock.backtest.templates.base import Template


def signals(close: pl.Series, params: Mapping, contracts_dir: Path) -> list[int]:
    periods = {name: params[name] for name in ("fast", "slow", "signal")}
    macd = indicators.compute("macd", pl.DataFrame({"close": close}), periods, contracts_dir=contracts_dir)
    held = macd["dif"] > (macd["signal"] if params["rule"] == "dif_above_signal" else 0.0)
    return held.fill_null(False).cast(pl.Int8).to_list()


TEMPLATE = Template(
    id="macd_cross",
    title="MACD 交叉",
    signals=signals,
    constraints=(("fast", "<", "slow"),),
    indicator_params={name: ("macd", name) for name in ("fast", "slow", "signal")},
)
