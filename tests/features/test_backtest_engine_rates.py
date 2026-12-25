"""`run_backtest` 的逐根費率（計畫 §4 P7）：純量用法逐位元不變，序列依所在那一根計收。"""

from __future__ import annotations

import random
import struct

import pytest

from kstock.backtest.engine import run_backtest


def _bits(values) -> bytes:
    return struct.pack(f"<{len(values)}d", *values)


def _series(seed: int, n: int = 400) -> tuple[list[int], list[float]]:
    rng = random.Random(seed)
    close, price = [], 100.0
    for _ in range(n):
        price *= 1.0 + rng.uniform(-0.07, 0.07)
        close.append(round(price, 2))
    return [rng.choice((-1, 0, 1, 1)) for _ in range(n)], close


@pytest.mark.parametrize("seed", range(5))
def test_constant_series_is_bit_identical_to_scalar(seed):
    signals, close = _series(seed)
    n = len(close)
    scalar = run_backtest(signals, close, fee_rate=0.001425, slippage_rate=0.0007, tax_rate=0.003)
    series = run_backtest(signals, close, fee_rate=[0.001425] * n, slippage_rate=0.0007, tax_rate=(0.003,) * n)
    assert _bits(series.equity) == _bits(scalar.equity)
    assert _bits(series.daily_returns) == _bits(scalar.daily_returns)
    for name in ("total_return", "annual_return", "volatility", "sharpe", "max_drawdown", "win_rate"):
        assert _bits([getattr(series, name)]) == _bits([getattr(scalar, name)]), name
    assert (series.positions, series.trade_count) == (scalar.positions, scalar.trade_count)


def test_series_rate_is_charged_on_its_own_bar():
    # 第 0、2 根收盤產生訊號 → 第 1 根起持有、第 3 根起空手；成本記在第 1、3 根
    close = [10.0, 10.0, 10.0, 10.0, 10.0]
    fees = [0.5, 0.01, 0.5, 0.02, 0.5]
    taxes = [0.5, 0.5, 0.5, 0.003, 0.5]
    result = run_backtest([1, 1, 0, 0, 0], close, fee_rate=fees, tax_rate=taxes)
    assert result.daily_returns == [0.0, -0.01, 0.0, -0.02 - 0.003, 0.0]


@pytest.mark.parametrize("name", ["fee_rate", "tax_rate"])
def test_series_length_must_match_close(name):
    with pytest.raises(ValueError, match=name):
        run_backtest([0, 1, 0], [1.0, 2.0, 3.0], **{name: [0.001, 0.001]})
