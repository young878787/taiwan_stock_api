"""策略用的技術指標：輸入、輸出都是「日期 × 股票」的矩陣，一次算完全部股票。

與網頁積木用同一份計算核心。每檔只看有值的日子（停牌不佔天數）；天數不足時為 NaN，與 NaN 比較的結果是不成立。
也可以直接用 numpy，但只能用當天以前的資料。
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from kstock.backtest.blocks import kernels

__all__ = ["atr", "cross_mean", "cross_rank", "ema", "group_mean", "group_rank", "highest", "lag", "latch", "lowest", "mean", "rsi", "streak", "total"]


def _matrix(x: np.ndarray, dtype: type = np.float64) -> np.ndarray:
    if not isinstance(x, np.ndarray) or x.ndim != 2:
        raise TypeError(f"要傳入「日期 × 股票」的矩陣，收到 {type(x).__name__}")
    x = np.asarray(x, dtype=dtype)
    if not x.flags.writeable:
        x = x.view()
        try:
            x.flags.writeable = True  # 核心只讀不寫；唯讀陣列在 Numba 是另一種型別，會多編譯一次
        except ValueError:
            x = x.copy()
    return x


def _days(n: int) -> int:
    if isinstance(n, bool) or not isinstance(n, int | np.integer) or n < 1:
        raise ValueError(f"天數必須是 1 以上的整數，收到 {n!r}；負數等於讀未來的資料")
    return int(n)


def ema(x: np.ndarray, n: int) -> np.ndarray:
    """指數移動平均，種子為前 n 根的平均。"""
    return kernels.ema(_matrix(x), _days(n))


def mean(x: np.ndarray, n: int) -> np.ndarray:
    """最近 n 根的平均。"""
    return kernels.mean(_matrix(x), _days(n))


def total(x: np.ndarray, n: int) -> np.ndarray:
    """最近 n 根的加總。"""
    return kernels.total(_matrix(x), _days(n))


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int) -> np.ndarray:
    """平均真實區間：最近 n 根的簡單平均，單位是價格；除以收盤就是波動幅度。"""
    return kernels.atr(_matrix(high), _matrix(low), _matrix(close), _days(n))


def rsi(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder RSI，0～100。"""
    return kernels.rsi(_matrix(x), _days(n))


def highest(x: np.ndarray, n: int) -> np.ndarray:
    """最近 n 根的最大值，含當根；要不含當根就先 lag(x, 1)。"""
    return kernels.highest(_matrix(x), _days(n))


def lowest(x: np.ndarray, n: int) -> np.ndarray:
    """最近 n 根的最小值，含當根；要不含當根就先 lag(x, 1)。"""
    return kernels.lowest(_matrix(x), _days(n))


def lag(x: np.ndarray, n: int) -> np.ndarray:
    """n 根以前的值。"""
    return kernels.lag(_matrix(x), _days(n))


def streak(x: np.ndarray) -> np.ndarray:
    """連續大於 0（或連續成立）的根數。"""
    return kernels.streak(_matrix(x))


def latch(enter: np.ndarray, leave: np.ndarray) -> np.ndarray:
    """有狀態的條件：enter 成立後一直成立，直到 leave 成立。"""
    return kernels.latch(_matrix(enter, np.bool_), _matrix(leave, np.bool_))


def cross_rank(x: np.ndarray, members: np.ndarray) -> np.ndarray:
    """每天在名單內由大到小的名次，1 是最大；不在名單內或沒有值為 NaN。`members` 用 data.members。"""
    x = np.where(members, _matrix(x), np.nan)
    order = np.argsort(-x, axis=1, kind="stable")  # NaN 排最後；同分依代碼
    place = np.empty(x.shape)
    np.put_along_axis(place, order, np.broadcast_to(np.arange(1.0, x.shape[1] + 1), x.shape), axis=1)
    return np.where(np.isnan(x), np.nan, place)


def cross_mean(x: np.ndarray, members: np.ndarray) -> np.ndarray:
    """每天名單內股票的平均；每一欄的值都相同，可以直接和 x 比較。`members` 用 data.members。"""
    x = _matrix(x)
    use = members & ~np.isnan(x)
    count = use.sum(axis=1)
    average = np.where(use, x, 0.0).sum(axis=1) / np.where(count > 0, count, np.nan)
    return np.broadcast_to(average[:, None], x.shape)


def _groups(x: np.ndarray, groups: np.ndarray, members: np.ndarray, one: Callable[[np.ndarray, np.ndarray], np.ndarray]) -> np.ndarray:
    x = _matrix(x)
    if not isinstance(groups, np.ndarray) or groups.shape != (x.shape[1],):
        raise TypeError("groups 要傳入每檔股票一個名稱的陣列，例如 data.industry")
    out = np.empty(x.shape)
    for name in np.unique(groups):
        own = groups == name
        out[:, own] = one(x[:, own], members[:, own])
    return out


def group_mean(x: np.ndarray, groups: np.ndarray, members: np.ndarray) -> np.ndarray:
    """每天同產業、在名單內股票的平均；同產業各欄的值相同。`groups` 用 data.industry，`members` 用 data.members。"""
    return _groups(x, groups, members, cross_mean)


def group_rank(x: np.ndarray, groups: np.ndarray, members: np.ndarray) -> np.ndarray:
    """每天在同產業、名單內由大到小的名次，1 是最大；不在名單內或沒有值為 NaN。`groups` 用 data.industry。"""
    return _groups(x, groups, members, cross_rank)
