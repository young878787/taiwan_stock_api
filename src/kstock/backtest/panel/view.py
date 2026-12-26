"""積木看到的資料：選定標的、選定週期的矩陣（價格已復權）。

週、月 K 的規則與前端 `web/src/chart/model/resample.ts` 相同（`contracts/fixtures/resample/`）：
週＝ISO 週、月＝曆月，無成交的日子不參與價格，先復權再重採樣。訊號在該週期最後一個交易日才成立；
資料末端那個週期無法確定是否走完，一律不產生訊號。
"""

from __future__ import annotations

import threading
from datetime import date

import numpy as np

from kstock.backtest.panel.fields import FIELDS, PRICES
from kstock.backtest.panel.model import FloatMatrix, Panel

TIMEFRAMES = ("1d", "1w", "1mo")
_REDUCE = {"max": np.fmax.reduceat, "min": np.fmin.reduceat}


def _bucket(day: date, timeframe: str) -> int:
    if timeframe == "1w":
        return (day.toordinal() - 1) // 7  # 0001-01-01 是星期一
    return day.year * 12 + day.month


def _edge(matrix: FloatMatrix, starts: np.ndarray, *, last: bool) -> FloatMatrix:
    """每個週期第一個（或最後一個）有值的格子。"""
    ends = np.append(starts[1:], matrix.shape[0])
    out = np.full((starts.size, matrix.shape[1]), np.nan, dtype=matrix.dtype, order="F")
    longest = int((ends - starts).max())
    for step in range(longest):
        rows = ends - 1 - step if last else starts + step
        inside = (rows >= starts) & (rows < ends)
        picked = matrix[rows[inside]]
        current = out[inside]
        out[inside] = np.where(np.isnan(current), picked, current)
    return out


class View:
    """`columns` 為面板的欄號（None＝全部，不複製）。各欄位第一次用到才算，算過就留著。"""

    def __init__(self, panel: Panel, columns: np.ndarray | None = None, timeframe: str = "1d") -> None:
        if timeframe not in TIMEFRAMES:
            raise ValueError(f"未知週期：{timeframe}")
        self.panel = panel
        self.columns = columns
        self.timeframe = timeframe
        self._cache: dict[str, FloatMatrix] = {}
        self._lock = threading.RLock()
        days = len(panel.days)
        if timeframe == "1d":
            self.starts = np.arange(days)
            self.signal_rows = self.starts
        else:
            keys = np.array([_bucket(day, timeframe) for day in panel.days])
            self.starts = np.flatnonzero(np.diff(keys, prepend=keys[0] - 1))
            self.signal_rows = np.append(self.starts[1:] - 1, days - 1)

    @property
    def shape(self) -> tuple[int, int]:
        return self.starts.size, self.panel.shape[1] if self.columns is None else self.columns.size

    def signal_days(self) -> np.ndarray:
        """哪些交易日的收盤會評估訊號。"""
        flags = np.zeros(len(self.panel.days), dtype=np.uint8)
        flags[self.signal_rows if self.timeframe == "1d" else self.signal_rows[:-1]] = 1
        return flags

    def take(self, matrix: np.ndarray) -> np.ndarray:
        """面板矩陣 → 選定的標的（仍為每日）。"""
        return matrix if self.columns is None else np.asfortranarray(matrix[:, self.columns])

    def daily(self, name: str) -> FloatMatrix:
        """每日欄位；價格為復權價。"""
        with self._lock:
            key = f"1d:{name}"
            if key not in self._cache:
                if name in PRICES:
                    raw = self.take(getattr(self.panel, name))
                    self._cache[key] = raw * self.take(self.panel.factor)
                else:
                    self._cache[key] = self.take(self.panel.extra(name))
            return self._cache[key]

    def __getitem__(self, name: str) -> FloatMatrix:
        """本週期的欄位。"""
        if self.timeframe == "1d":
            return self.daily(name)
        with self._lock:
            if name not in self._cache:
                self._cache[name] = self._resample(self.daily(name), FIELDS[name].how)
            return self._cache[name]

    def _resample(self, matrix: FloatMatrix, how: str) -> FloatMatrix:
        if how in _REDUCE:
            return np.asfortranarray(_REDUCE[how](matrix, self.starts, axis=0))
        if how == "sum":
            present = np.add.reduceat(~np.isnan(matrix), self.starts, axis=0, dtype=np.int32)
            total = np.add.reduceat(np.nan_to_num(matrix, nan=0.0), self.starts, axis=0)
            return np.asfortranarray(np.where(present > 0, total, np.nan).astype(matrix.dtype))
        if how == "end":
            return np.asfortranarray(matrix[self.signal_rows])
        return _edge(matrix, self.starts, last=how == "last")

    def expand(self, matrix: np.ndarray, fill: float = 0) -> np.ndarray:
        """本週期的結果 → 每日矩陣：值放在訊號日，其餘為 `fill`。C 順序，供模擬逐日讀取。"""
        if self.timeframe == "1d":
            return np.ascontiguousarray(matrix)
        out = np.full((len(self.panel.days), matrix.shape[1]), fill, dtype=matrix.dtype)
        out[self.signal_rows] = matrix
        return out
