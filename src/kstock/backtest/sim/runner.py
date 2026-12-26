"""核心的外層：把設定、成本表與訊號整理成核心要的陣列。"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from datetime import date
from functools import cached_property

import numpy as np

from kstock.backtest.sim import core

MODES = {"next_open": core.NEXT_OPEN, "next_close": core.NEXT_CLOSE, "same_close": core.SAME_CLOSE}


@dataclass(frozen=True)
class Settings:
    """撮合與記帳的設定；比率為小數（10% ＝ 0.1），沒有設定的出場條件為 None。"""

    capital_twd: float
    max_positions: int
    reentry: str = "after_reset"
    execution: str = "next_open"
    lot: int = 1
    slippage: float = 0.0
    min_commission_twd: float = 20.0
    stop_loss: float | None = None
    take_profit: float | None = None
    trailing_stop: float | None = None
    max_hold: int | None = None
    rank_out: int | None = None
    atr_stop: float | None = None  # ATR 的倍數；ATR 由 `Signals` 給
    breakeven: float | None = None
    profit_lock: float | None = None
    profit_lock_trail: float | None = None
    atr_trail: float | None = None
    stale_exit: int | None = None
    stale_exit_gain: float | None = None
    time_exit: int | None = None
    time_exit_gain: float | None = None
    max_weight: float = 1.0  # 單檔買進金額占當時權益的上限；1＝只受現金限制
    price_limits: bool = False  # 漲停買不到、跌停賣不掉；開啟時 `run` 要給漲跌停價

    def without_exits(self) -> Settings:
        """清空全部出場設定，用於買進持有的對照。"""
        return replace(self, **dict.fromkeys(EXITS))

    def packed(self) -> np.ndarray:
        return core.pack(
            capital=self.capital_twd,
            max_positions=self.max_positions,
            reset=float(self.reentry == "after_reset"),
            lot=self.lot,
            slippage=self.slippage,
            minimum=self.min_commission_twd,
            stop=self.stop_loss,
            take=self.take_profit,
            trail=self.trailing_stop,
            max_hold=self.max_hold,
            rank_out=self.rank_out,
            atr_stop=self.atr_stop,
            breakeven=self.breakeven,
            lock=self.profit_lock,
            lock_trail=self.profit_lock_trail,
            atr_trail=self.atr_trail,
            stale=self.stale_exit,
            stale_gain=self.stale_exit_gain,
            time=self.time_exit,
            time_gain=self.time_exit_gain,
            max_weight=self.max_weight,
        )


EXITS = tuple(f.name for f in fields(Settings) if f.default is None)  # 出場設定都是「沒有設定為 None」，其他設定都有值


@dataclass(frozen=True)
class Market:
    """模擬要的行情；矩陣為 [交易日, 標的]、Fortran 順序；價格是原始價。"""

    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    factor: np.ndarray
    final: np.ndarray
    commission: np.ndarray  # [交易日, 類別]，未乘折數
    tax: np.ndarray
    category: np.ndarray

    @cached_property
    def priced(self) -> np.ndarray:
        return np.ascontiguousarray(~np.isnan(self.close))


@dataclass(frozen=True)
class Signals:
    """矩陣為 [交易日, 標的]、C 順序；`score` 為 None 時依代碼排序，`weight` 為 None 時平均分配。"""

    day: np.ndarray
    state: np.ndarray
    allow: np.ndarray
    leave: np.ndarray
    pool: np.ndarray
    score: np.ndarray | None = None
    weight: np.ndarray | None = None  # 每檔金額的倍數，1＝平均分配的一份；NaN 或 ≤ 0 不買
    # 平均真實區間（復權價），[交易日, 標的]、Fortran 順序；`atr_stop` 看訊號日、`atr_trail` 看當日
    atr_stop: np.ndarray | None = None
    atr_trail: np.ndarray | None = None


@dataclass(frozen=True)
class Outcome:
    equity: np.ndarray
    cash: np.ndarray
    holding: np.ndarray
    largest: np.ndarray  # 每日市值最大的一檔
    trades: np.ndarray
    unfilled: np.ndarray


class CostError(ValueError):
    """成本表沒有涵蓋回測區間。"""


def cost_tables(entries: list[dict], days: list[date], categories: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """成本表（contracts/cost_schedule.json）→ [交易日, 類別] 的手續費率與證交稅率（B16：依成交日查）。"""
    commission, tax = np.full((len(days), len(categories)), np.nan), np.full((len(days), len(categories)), np.nan)
    iso = np.array([day.isoformat() for day in days])
    for entry in reversed(entries):  # 同一天有多筆時以先列出的為準
        if entry["category"] not in categories:
            continue
        inside = (iso >= entry["effective_from"]) & (iso <= (entry["effective_to"] or "9999-12-31"))
        k = categories.index(entry["category"])
        commission[inside, k], tax[inside, k] = entry["commission_rate"], entry["sell_tax_rate"]
    missing = np.argwhere(np.isnan(commission))
    if missing.size:
        raise CostError(f"成本表沒有 {categories[missing[0][1]]} 在 {iso[missing[0][0]]} 的費率")
    return commission, tax


def run(
    market: Market, signals: Signals, settings: Settings, first: int, last: int, *, discount: float = 1.0, limits: tuple[np.ndarray, np.ndarray] | None = None,
) -> Outcome:
    """模擬 [first, last] 列（含）。`limits`：`sim.limits` 算出的（漲停價, 跌停價），設定開啟時才使用。"""
    score = np.empty((0, 0)) if signals.score is None else signals.score
    if settings.price_limits and limits is None:
        raise ValueError("開啟漲跌停模擬時要給漲跌停價")
    unused = np.empty((0, 0))
    weight = unused if signals.weight is None else signals.weight
    up, down = limits if settings.price_limits else (unused, unused)
    risks = []
    for name in ("atr_stop", "atr_trail"):
        wanted, risk = getattr(settings, name) is not None, getattr(signals, name)
        if wanted and risk is None:
            raise ValueError(f"設定了 {name} 時要給平均真實區間")
        risks.append(risk if wanted else unused)
    return Outcome(
        *core.simulate(
            first, last, MODES[settings.execution],
            market.open.T, market.high.T, market.low.T, market.close.T, market.factor.T, market.final.T, market.priced,
            market.commission * discount, market.tax, market.category,
            signals.day, signals.state, signals.allow, signals.leave, signals.pool, score, weight,
            up.T, down.T, risks[0].T, risks[1].T,
            settings.packed(),
        )
    )
