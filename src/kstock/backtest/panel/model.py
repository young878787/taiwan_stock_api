"""面板的資料結構。矩陣一律 [交易日, 標的]、Fortran 順序（指標逐檔計算時記憶體連續）；沒有值為 NaN。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import polars as pl

from kstock.quality.price_jumps import PriceLimits

FloatMatrix = np.ndarray
Loader = Callable[["Panel", str], dict[str, FloatMatrix]]


@dataclass
class Panel:
    data_version: str
    days: list[date]
    symbols: list[str]  # 代碼升冪；同分時的先後就是欄的先後
    names: list[str]
    categories: list[str]  # stock／etf／etn／bond_etf
    common: np.ndarray  # 普通股
    industries: list[str]  # 現行產業，見 panel.industry
    # 原始價；開高低收同時有值或同時為 NaN
    open: FloatMatrix
    high: FloatMatrix
    low: FloatMatrix
    close: FloatMatrix
    factor: FloatMatrix  # 向後復權因子（含 B10 修正），每一格都有值
    listed: np.ndarray  # 有這一列（含沒有成交）
    final: np.ndarray  # 該段掛牌期間的最後有價日（下市）
    share_ratio: list[tuple[int, int, float]]  # （標的, 生效日, 股數倍率的倒數），見 build._share_events
    benchmark: np.ndarray  # TAIEX 報酬指數
    excluded: dict[str, int]  # B8 排除的列數
    jumps: pl.DataFrame  # B10（price_jumps.JUMP_SCHEMA）
    limits: PriceLimits  # 漲跌幅與升降單位表
    event_span: tuple[date, date] | None  # 復權事件的最早與最晚日
    loader: Loader
    _extra: dict[str, FloatMatrix] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def shape(self) -> tuple[int, int]:
        return self.close.shape

    def column(self, symbol: str) -> int | None:
        at = int(np.searchsorted(np.array(self.symbols), symbol))
        return at if at < len(self.symbols) and self.symbols[at] == symbol else None

    def extra(self, name: str) -> FloatMatrix:
        """價格以外的欄位：第一次用到才讀，同一張表的欄位一起讀。"""
        with self._lock:
            if name not in self._extra:
                self._extra.update(self.loader(self, name))
            return self._extra[name]

    def nbytes(self) -> int:
        base = (self.open, self.high, self.low, self.close, self.factor, self.listed, self.final)
        return sum(m.nbytes for m in (*base, *self._extra.values()))
