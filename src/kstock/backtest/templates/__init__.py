"""回測模板註冊（D8）。新增模板＝加一個模組、在 `TEMPLATES` 登錄，並同步 contracts/strategy_spec_v1.schema.json。

訊號一律是「第 t 根收盤後的 0／1 目標部位」，只用第 t 根以前（含）的價格。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock.backtest.templates import breakout, ema_cross, macd_cross, rsi_band
from kstock.backtest.templates.base import ParamError, Template
from kstock.config.settings import settings

TEMPLATES: dict[str, Template] = {
    module.TEMPLATE.id: module.TEMPLATE for module in (ema_cross, macd_cross, rsi_band, breakout)
}


def signals(template: str, close: pl.Series, params: Mapping, *, contracts_dir: Path | None = None) -> list[int]:
    """`close`：單一標的、依時間升冪、無缺值的（復權）收盤價。"""
    return TEMPLATES[template].signals(close, params, contracts_dir or settings.contracts_dir)


def check_params(template: str, params: Mapping, *, contracts_dir: Path | None = None) -> None:
    TEMPLATES[template].check_params(params, contracts_dir or settings.contracts_dir)


__all__ = ["TEMPLATES", "ParamError", "Template", "check_params", "signals"]
