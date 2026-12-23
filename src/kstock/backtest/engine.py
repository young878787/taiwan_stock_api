"""向量化回測引擎（第一版：單標的，做多/空手/放空）。

避免前視偏差：t 日收盤後產生的訊號，最早 t+1 日才開始持倉。
成本（AGENTS 評估規則）：手續費買賣各收、證交稅只在賣出（部位減少，含放空賣出）時收；
預設為台股股票純現金口徑，來回約 0.585%。ETF 等其他類別由呼叫端依成本表傳入 tax_rate（ADR 0006）。
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

TRADING_DAYS = 252


@dataclass
class BacktestResult:
    equity: list[float]
    daily_returns: list[float]
    positions: list[int]
    total_return: float
    annual_return: float
    volatility: float
    sharpe: float
    max_drawdown: float
    trade_count: int
    win_rate: float


def _floats(values) -> list[float]:
    return [float(v) for v in values]


def _rates(value: float | Iterable[float], n: int, name: str) -> list:
    """純量 → 每根同值（保留原物件，算式逐位元不變）；序列 → 長度須等於 close。"""
    if not isinstance(value, Iterable):
        return [value] * n
    rates = _floats(value)
    if len(rates) != n:
        raise ValueError(f"{name} 序列與 close 長度必須一致（{len(rates)} != {n}）")
    return rates


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _std(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((v - m) ** 2 for v in xs) / (len(xs) - 1))


def run_backtest(
    signals,
    close,
    fee_rate: float | Iterable[float] = 0.001425,
    slippage_rate: float = 0.0,
    freq: int = TRADING_DAYS,
    tax_rate: float | Iterable[float] = 0.003,
) -> BacktestResult:
    """訊號向量化回測。

    參數:
        signals: 每日收盤後的訊號（1=做多、0=空手、-1=放空），長度 = close 長度。
        close: 每日收盤價序列。
        fee_rate: 單邊手續費率（台股預設 0.1425%）。純量，或與 close 等長的逐根序列。
        slippage_rate: 單邊滑價比例（於換倉日按換手量扣除，持有期間不計）。
        freq: 年化交易日數（預設 252）。
        tax_rate: 賣出證交稅率（股票 0.3%、ETF 0.1%；依部位減少量計收）。純量或逐根序列。

    逐根序列的第 i 個值套用在第 i 根記帳的成本。第 i 根的部位變動是以第 i−1 根收盤成交的，
    依「成交日」查稅率表的呼叫端須用第 i−1 根的日期（第 0 根不計成本）。
    """
    if not close:
        raise ValueError("close 不可以為空")
    prices = _floats(close)
    sig = [int(s) for s in signals]
    if len(sig) != len(prices):
        raise ValueError(f"signals 與 close 長度必須一致（{len(sig)} != {len(prices)}）")

    fees = _rates(fee_rate, len(prices), "fee_rate")
    taxes = _rates(tax_rate, len(prices), "tax_rate")

    positions = [0] * len(prices)
    for i in range(1, len(sig)):
        positions[i] = sig[i - 1]

    strat: list[float] = [0.0] * len(prices)
    for i in range(1, len(prices)):
        if prices[i - 1] == 0.0:
            continue
        raw_return = prices[i] / prices[i - 1] - 1.0
        turnover = abs(positions[i] - positions[i - 1])
        sold = max(0, positions[i - 1] - positions[i])  # 部位減少＝賣出（平多或放空）
        # 成本只在換倉日扣除：fee 與滑價按換手量（單邊費率），證交稅只按賣出量
        strat[i] = positions[i] * raw_return - turnover * (fees[i] + slippage_rate) - sold * taxes[i]

    equity: list[float] = [1.0]
    for r in strat[1:]:
        equity.append(equity[-1] * (1.0 + r))

    n = len(prices)
    total_return = equity[-1] - 1.0 if n > 1 else 0.0
    annual_return = (1.0 + total_return) ** (freq / n) - 1.0 if n > 2 else 0.0

    # 波動度與 Sharpe 用全部交易日（第 0 日無報酬除外）；只取非零日會排除持有不動與空手日而高估
    daily = strat[1:]
    vol = _std(daily) * math.sqrt(freq)
    sharpe = (_mean(daily) / _std(daily) * math.sqrt(freq)) if _std(daily) > 0 else 0.0
    active = [r for r in strat if r != 0.0]

    peak = 1.0
    max_drawdown = 0.0
    for e in equity:
        peak = max(peak, e)
        if peak > 0:
            max_drawdown = max(max_drawdown, 1.0 - e / peak)

    trade_count = 0
    for i in range(1, len(positions)):
        if positions[i] != positions[i - 1]:
            trade_count += 1

    winners = sum(1 for r in active if r > 0)
    win_rate = winners / len(active) if active else 0.0

    return BacktestResult(
        equity=equity,
        daily_returns=strat,
        positions=positions,
        total_return=total_return,
        annual_return=annual_return,
        volatility=vol,
        sharpe=sharpe,
        max_drawdown=max_drawdown,
        trade_count=trade_count,
        win_rate=win_rate,
    )