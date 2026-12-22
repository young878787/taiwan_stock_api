"""通道突破（有狀態）：收盤 > 前 entry_n 根最高收盤進場，< 前 exit_n 根最低收盤出場（皆不含當根）。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock.backtest.templates.base import Template, latch


def signals(close: pl.Series, params: Mapping, contracts_dir: Path) -> list[int]:
    before = close.shift(1)
    entries = (close > before.rolling_max(params["entry_n"])).fill_null(False).to_list()
    exits = (close < before.rolling_min(params["exit_n"])).fill_null(False).to_list()
    return latch(entries, exits)


TEMPLATE = Template(id="breakout", title="通道突破", signals=signals)
