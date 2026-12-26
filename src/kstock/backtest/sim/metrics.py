"""績效指標（計畫書 2.5）。定義的文字說明在積木目錄的 `metrics`，算法與參考實作相同。"""

from __future__ import annotations

import math
from datetime import date

import numpy as np
from numba import njit

from kstock.backtest.sim.core import LIMIT_UP, NO_CASH, NO_LOT, NONE

DAYS_PER_YEAR = 365.25
TRADING_DAYS = 252


@njit(nogil=True, cache=True)
def _curve(equity, ordinals, base):
    """（日報酬平均, 標準差, 下行標準差, 最大回撤, 最長回撤日曆天數）。"""
    n = equity.size
    mean = total = down = 0.0
    before = base
    returns = np.empty(max(n - 1, 0))
    for i in range(1, n):  # 日報酬自第二個交易日起算；第一天收盤前的成本併入第一筆
        r = equity[i] / before - 1.0
        returns[i - 1] = r
        total += r
        down += min(r, 0.0) ** 2
        before = equity[i]
    count = returns.size
    std = downside = 0.0
    if count:
        mean = total / count
        downside = math.sqrt(down / count)
    if count > 1:
        std = math.sqrt(np.sum((returns - mean) ** 2) / (count - 1))
    peak, peak_day, worst, longest = base, ordinals[0], 0.0, 0
    for i in range(n):
        if equity[i] >= peak:
            peak, peak_day = equity[i], ordinals[i]
        else:
            worst = max(worst, 1.0 - equity[i] / peak)
            longest = max(longest, ordinals[i] - peak_day)
    return mean, std, downside, worst, longest


def curve_metrics(equity: np.ndarray, ordinals: np.ndarray, base: float) -> dict:
    """`ordinals`：每個交易日的 `date.toordinal()`。分母為 0 的指標為 None。"""
    total = float(equity[-1]) / base - 1.0
    days = int(ordinals[-1] - ordinals[0])
    annual = (1.0 + total) ** (DAYS_PER_YEAR / days) - 1.0 if days else 0.0
    mean, std, downside, worst, longest = _curve(equity, ordinals, float(base))
    yearly = math.sqrt(TRADING_DAYS)
    return {
        "total_return": total,
        "annual_return": annual,
        "sharpe": mean / std * yearly if std > 0 else None,
        "sortino": mean / downside * yearly if downside > 0 else None,
        "volatility": std * yearly,
        "max_drawdown": float(worst),
        "longest_drawdown_days": int(longest),
        "calmar": annual / worst if worst > 0 else None,
    }


def order_stats(trades: np.ndarray, unfilled: np.ndarray) -> dict:
    closed = trades[trades["reason"] != NONE]
    count = closed.size
    profit = closed["profit"]
    wins, losses = profit[profit > 0], profit[profit <= 0]
    lost = math.fsum(losses)
    returns = profit / (closed["entry_amount"] + closed["entry_cost"])
    return {
        "closed_trades": count,
        "open_positions": trades.size - count,
        "buy_orders": trades.size,
        "sell_orders": count,
        "unfilled_cash": int((unfilled["reason"] == NO_CASH).sum()),
        "unfilled_lot": int((unfilled["reason"] == NO_LOT).sum()),
        "unfilled_limit_up": int((unfilled["reason"] == LIMIT_UP).sum()),
        "delayed_limit_down": int((trades["delayed"] > 0).sum()),
        "win_rate": wins.size / count if count else None,
        "profit_factor": math.fsum(wins) / -lost if lost < 0 else None,
        "avg_win_twd": math.fsum(wins) / wins.size if wins.size else None,
        "avg_loss_twd": lost / losses.size if losses.size else None,
        "avg_return": math.fsum(returns) / count if count else None,
        "avg_holding_days": int((closed["exit_row"] - closed["entry_row"]).sum()) / count if count else None,
    }


def periods(days: list[date], equity: np.ndarray, base: float, *, monthly: bool) -> list[dict]:
    """逐年或逐月：報酬以前一期期末權益為底；回撤只看期內。"""
    keys = np.array([day.year * 100 + (day.month if monthly else 0) for day in days])
    starts = np.flatnonzero(np.diff(keys, prepend=-1))
    rows, opening = [], float(base)
    for start, end in zip(starts, [*starts[1:], len(days)], strict=True):
        own = equity[start:end]
        peak = np.maximum(np.maximum.accumulate(own), opening)
        year, month = divmod(int(keys[start]), 100)
        closing = float(own[-1])
        rows.append(
            {
                "period": f"{year}-{month:02d}" if monthly else str(year),
                "net_profit_twd": closing - opening,
                "net_return": closing / opening - 1.0,
                "max_drawdown": max(0.0, float((1.0 - own / peak).max())),
            }
        )
        opening = closing
    return rows
