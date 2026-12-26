"""積木共用的時間序列運算：輸入、輸出都是「K 棒 × 標的」矩陣。

每檔只看有值的 K 棒（NaN 跳過、不佔天數），與 `kstock.indicators` 對單檔序列的結果相同。
視窗沒有裝滿時為 NaN（B19：暖機不足就不產生訊號）。
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

# 內部以 [標的, K 棒] 的 C 順序計算：只有一檔時型別也不變，不會多編譯一次


@njit(nogil=True, cache=True)
def _pack(row, values, at):
    """把有值的 K 棒收攏到前面；回傳根數。"""
    count = 0
    for i in range(row.size):
        if not math.isnan(row[i]):
            values[count], at[count] = row[i], i
            count += 1
    return count


@njit(nogil=True, cache=True)
def _total(x, n):
    """移動加總，帶誤差補償：長序列不累積誤差。"""
    out = np.full(x.shape, np.nan)
    v, at = np.empty(x.shape[1]), np.empty(x.shape[1], np.int64)
    for c in range(x.shape[0]):
        count = _pack(x[c], v, at)
        total = lost = 0.0
        for i in range(count):
            for change in (v[i], -v[i - n] if i >= n else 0.0):
                moved = total + change
                lost += (total - moved) + change if abs(total) >= abs(change) else (change - moved) + total
                total = moved
            if i >= n - 1:
                out[c, at[i]] = total + lost
    return out


@njit(nogil=True, cache=True)
def _smooth(x, n, alpha):
    """指數平滑，種子為前 n 根平均。"""
    out = np.full(x.shape, np.nan)
    v, at = np.empty(x.shape[1]), np.empty(x.shape[1], np.int64)
    for c in range(x.shape[0]):
        count = _pack(x[c], v, at)
        if count < n:
            continue
        y = 0.0
        for i in range(n):
            y += v[i]
        y /= n
        out[c, at[n - 1]] = y
        for i in range(n, count):
            y = alpha * v[i] + (1.0 - alpha) * y
            out[c, at[i]] = y
    return out


@njit(nogil=True, cache=True)
def _highest(x, n, sign):
    """視窗內最大值；`sign` 為 −1 時是最小值。"""
    out = np.full(x.shape, np.nan)
    v, at = np.empty(x.shape[1]), np.empty(x.shape[1], np.int64)
    for c in range(x.shape[0]):
        count = _pack(x[c], v, at)
        best = -1
        for i in range(count):
            if best <= i - n:  # 最大值離開視窗，重找
                best = max(i - n + 1, 0)
                for k in range(best + 1, i + 1):
                    if sign * v[k] >= sign * v[best]:
                        best = k
            elif best < 0 or sign * v[i] >= sign * v[best]:
                best = i
            if i >= n - 1:
                out[c, at[i]] = v[best]
    return out


@njit(nogil=True, cache=True)
def _lag(x, n):
    out = np.full(x.shape, np.nan)
    v, at = np.empty(x.shape[1]), np.empty(x.shape[1], np.int64)
    for c in range(x.shape[0]):
        count = _pack(x[c], v, at)
        for i in range(n, count):
            out[c, at[i]] = v[i - n]
    return out


@njit(nogil=True, cache=True)
def _streak(x):
    out = np.full(x.shape, np.nan)
    for c in range(x.shape[0]):
        run = 0
        for i in range(x.shape[1]):
            if not math.isnan(x[c, i]):
                run = run + 1 if x[c, i] > 0 else 0
                out[c, i] = run
    return out


@njit(nogil=True, cache=True)
def _latch(enter, leave):
    out = np.zeros(enter.shape, np.bool_)
    for c in range(enter.shape[0]):
        holding = False
        for i in range(enter.shape[1]):
            holding = not leave[c, i] if holding else enter[c, i]
            out[c, i] = holding
    return out


@njit(nogil=True, cache=True)
def _top(x, n, out):
    """每一天數值最大的 n 檔；同分依欄號。"""
    count = x.shape[1]
    keys = np.empty(count)
    for t in range(x.shape[0]):
        for j in range(count):
            keys[j] = math.inf if math.isnan(x[t, j]) else -x[t, j]
        order = np.argsort(keys, kind="mergesort")
        for i in range(min(n, count)):
            if keys[order[i]] < math.inf:
                out[t, order[i]] = True


def _rows(x: np.ndarray) -> np.ndarray:
    """→ [標的, K 棒] 的 C 順序；輸入是 Fortran 順序時不複製。"""
    return np.ascontiguousarray(x.T)


def total(x: np.ndarray, n: int) -> np.ndarray:
    return _total(_rows(x), n).T


def mean(x: np.ndarray, n: int) -> np.ndarray:
    return _total(_rows(x), n).T / n


def ema(x: np.ndarray, n: int) -> np.ndarray:
    return _smooth(_rows(x), n, 2.0 / (n + 1)).T


def highest(x: np.ndarray, n: int) -> np.ndarray:
    return _highest(_rows(x), n, 1.0).T


def lowest(x: np.ndarray, n: int) -> np.ndarray:
    return _highest(_rows(x), n, -1.0).T


def lag(x: np.ndarray, n: int) -> np.ndarray:
    """n 根以前的值。"""
    return _lag(_rows(x), n).T


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int) -> np.ndarray:
    """平均真實區間（簡單平均）；需要前一個收盤，所以第 n＋1 根才有值。"""
    before = lag(close, 1)
    return mean(np.maximum(high, before) - np.minimum(low, before), n)


def rsi(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder RSI；漲跌都為 0 時為 50。"""
    change = x - lag(x, 1)
    gain = _smooth(_rows(np.maximum(change, 0.0)), n, 1.0 / n).T
    loss = _smooth(_rows(np.maximum(-change, 0.0)), n, 1.0 / n).T
    with np.errstate(divide="ignore", invalid="ignore"):
        value = 100.0 - 100.0 / (1.0 + gain / loss)
    return np.where(loss == 0.0, np.where(gain > 0.0, 100.0, 50.0), value)


def streak(x: np.ndarray) -> np.ndarray:
    """連續為正的根數。"""
    return _streak(_rows(x)).T


def latch(enter: np.ndarray, leave: np.ndarray) -> np.ndarray:
    """有狀態的條件：空手時看 `enter`、成立中看 `leave`，每根最多轉換一次。"""
    return _latch(_rows(enter), _rows(leave)).T


def top(x: np.ndarray, n: int) -> np.ndarray:
    out = np.zeros(x.shape, dtype=np.bool_)
    _top(np.ascontiguousarray(x), n, out)
    return out
