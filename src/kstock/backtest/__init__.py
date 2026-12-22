"""回測：向量化引擎（`engine`，qlab 也用）與單標的模板回測（`run_strategy`，WP-H）。

`qlab` 只用引擎，故模板回測的部分延後匯入，避免它跟著載入服務層相依。
"""

from __future__ import annotations

from kstock.backtest.engine import TRADING_DAYS, BacktestResult, run_backtest

__all__ = ["run_backtest", "BacktestResult", "TRADING_DAYS", "BacktestInputError", "run_strategy", "spec_hash"]

_LAZY = {"BacktestInputError": "data", "run_strategy": "run", "spec_hash": "spec"}


def __getattr__(name: str):
    if name in _LAZY:
        from importlib import import_module

        return getattr(import_module(f"kstock.backtest.{_LAZY[name]}"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
