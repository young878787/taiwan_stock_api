"""第一版回測紀錄 → 第二版格式：設定改寫成積木，數字只留兩版定義相同的項目。"""

from __future__ import annotations

from typing import Any


def to_spec(old: dict[str, Any]) -> dict[str, Any]:
    """第一版固定單檔、訊號日收盤（盤後定價）成交、任意股數、未計最低手續費。"""
    cost = old.get("cost", {})
    return {
        "schema_version": 2,
        "name": "",
        "universe": {"block": "symbols", "params": {"symbols": [old["symbol"]]}},
        "period": {"start": old["start"], "end": old["end"]},
        "timeframe": "1d",
        "entry": {"block": old["template"], "params": old["params"]},
        "filters": [],
        "ranking": None,
        "exits": [{"block": "signal_off", "params": {}}],
        "portfolio": {"max_positions": 1, "reentry": "after_reset"},
        "execution": {"price": "same_close", "lot": 1, "slippage_bps": float(cost.get("slippage_bps") or 0.0)},
        "cost": {
            "schedule": "cost_schedule.json@1",
            "commission_discount": 1.0,
            "min_commission_twd": 20.0,
            "category_override": cost.get("category_override"),
        },
        "capital_twd": 1_000_000.0,
    }


def to_summary(result: dict[str, Any] | None) -> dict[str, Any] | None:
    """第一版的交易筆數是「部位變動次數」，與第二版不同，不沿用。"""
    if result is None:
        return None
    net = result["metrics"]["net"]
    return {
        "net_profit_twd": None,
        "total_return": net["total_return"],
        "annual_return": net["annual_return"],
        "sharpe": net["sharpe"],
        "max_drawdown": abs(net["max_drawdown"]),
        "closed_trades": None,
        "trials": None,
    }
