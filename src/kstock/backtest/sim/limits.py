"""每檔每日的漲跌停價（B23）；由日 K 推算，和參考實作 `backtest_ref.limit_prices` 相同。

基準＝前收；除權息日＝前收 × 前日因子 ÷ 當日因子，取最近的檔位。漲停向下、跌停向上取檔位。
不判定的格子為 NaN，照舊成交：非普通股（ETF 可能沒有漲跌幅限制）、上市前幾日、前一交易日沒有成交、B10 歸零的跳動日。
一律以「分」的整數計算，避免 100 × 1.1 這類浮點誤差。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

import numpy as np

from kstock.quality.price_jumps import RELISTED_AFTER, PriceLimits, Steps

_BATCH = 256  # 一次算這麼多檔，尖峰記憶體不隨全市場檔數增加


def _tick(cents: np.ndarray, steps: Steps) -> np.ndarray:
    """價格（分）所在的檔位（分，整數）。"""
    bounds = np.array([below * 100 for below, _ in steps[:-1]])
    ticks = np.array([round(tick * 100) for _, tick in steps], dtype=np.int64)
    return ticks[np.searchsorted(bounds, cents, side="right")]


def _pairs(previous: np.ndarray, before: np.ndarray, after: np.ndarray, rate: int, steps: Steps) -> tuple[np.ndarray, np.ndarray]:
    base = np.rint(previous * 100).astype(np.int64)
    moved = before != after
    if moved.any():
        reference = previous[moved] * 100 * before[moved] / after[moved]
        tick = _tick(reference, steps)
        base[moved] = np.floor(reference / tick + 0.5).astype(np.int64) * tick
    up, down = base * (100 + rate), base * (100 - rate)  # 單位為百分之一分
    above, below = _tick(up / 100, steps), _tick(down / 100, steps)
    return up // (100 * above) * above / 100, -(-down // (100 * below)) * below / 100


def _fresh(priced: np.ndarray, listed: np.ndarray, count: int) -> np.ndarray:
    """新上市（含長期缺席後重新掛牌）的前 `count` 個有價日。資料起點就在場的不是新上市。"""
    fresh = np.zeros(priced.shape, dtype=np.bool_)
    for c in range(priced.shape[1]):
        rows = np.flatnonzero(listed[:, c])
        if not rows.size:
            continue
        for start in rows[np.append(True, np.diff(rows) - 1 > RELISTED_AFTER)]:
            if start:
                fresh[start + np.flatnonzero(priced[start:, c])[:count], c] = True
    return fresh


def limit_prices(
    days: list[date], close: np.ndarray, factor: np.ndarray, listed: np.ndarray, common: np.ndarray, jumps: Iterable[tuple[int, int]], table: PriceLimits,
) -> tuple[np.ndarray, np.ndarray]:
    """（漲停價, 跌停價），[交易日, 標的]、Fortran 順序；`jumps` 是 B10 歸零的（列, 欄）。"""
    up, down = np.full(close.shape, np.nan, order="F"), np.full(close.shape, np.nan, order="F")
    skip = list(jumps)
    regimes = table.regimes(days)
    for start in range(0, close.shape[1], _BATCH):
        part = slice(start, start + _BATCH)
        priced = ~np.isnan(close[:, part])
        judged = np.zeros(priced.shape, dtype=np.bool_)
        judged[1:] = priced[1:] & priced[:-1] & common[part]
        judged &= ~_fresh(priced, listed[:, part], table.no_limit_days)
        for r, c in skip:
            if start <= c < start + _BATCH:
                judged[r, c - start] = False
        for first, stop, limit, steps in regimes:
            r, c = np.nonzero(judged[first:stop])
            r, c = r + first, c + start
            up[r, c], down[r, c] = _pairs(close[r - 1, c], factor[r - 1, c], factor[r, c], round(limit * 100), steps)
    return up, down


def unjudged(limits: tuple[np.ndarray, np.ndarray], trades: np.ndarray, delisted: int) -> int:
    """沒有判定漲跌停、照舊成交的買賣筆數；下市強制出場不算。"""
    up, down = limits
    sold = trades[(trades["exit_row"] >= 0) & (trades["reason"] != delisted)]
    bought = int(np.isnan(up[trades["entry_row"], trades["col"]]).sum())
    return bought + int(np.isnan(down[sold["exit_row"], sold["col"]]).sum())
