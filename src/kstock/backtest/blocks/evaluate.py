"""策略設定 ＋ 面板 → 模擬核心的輸入。

積木分批計算（每批 256 檔）：積木函式可以放心產生中間矩陣，尖峰記憶體不隨全市場檔數增加。
算過的訊號依「積木＋參數」留在快取，最佳化時只有變動的部分要重算。
"""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from kstock.backtest import sim
from kstock.backtest.blocks import kernels, library  # noqa: F401  載入就會登錄全部積木
from kstock.backtest.blocks.base import REGISTRY, Block
from kstock.backtest.panel import Panel, View
from kstock.backtest.sim import limits

CATEGORIES = ("stock", "etf", "etn", "bond_etf")
_BATCH = 256
_CACHE_BYTES = 768 * 2**20


class StrategyError(ValueError):
    """設定沒有錯，但這份資料做不了；訊息可直接給使用者看。"""


class Cache:
    """依位元組上限淘汰最久沒用的結果；同一個鍵只有一條執行緒計算，其餘等它算完。"""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._items: OrderedDict[Hashable, tuple[Any, int]] = OrderedDict()
        self._making: dict[Hashable, threading.Lock] = {}
        self._lock = threading.Lock()

    def get(self, key: Hashable, make: Callable[[], Any], size: Callable[[Any], int]) -> Any:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key][0]
            turn = self._making.setdefault(key, threading.Lock())
        with turn:
            with self._lock:
                if key in self._items:
                    return self._items[key][0]
            value = make()
            with self._lock:
                self._items[key] = (value, size(value))
                self._making.pop(key, None)
                while len(self._items) > 1 and sum(n for _, n in self._items.values()) > self.limit:
                    self._items.popitem(last=False)
            return value


class Data:
    """積木函式拿到的資料：一批標的的欄位矩陣，型別一律 float64。"""

    def __init__(self, view: View, start: int, stop: int, *, bars: bool) -> None:
        self._view, self._columns, self._bars = view, slice(start, stop), bars
        own = np.arange(len(view.panel.symbols)) if view.columns is None else view.columns
        self._own = own[self._columns]
        self.shape = (view.shape[0] if bars else len(view.panel.days), self._own.size)

    def __getitem__(self, name: str) -> np.ndarray:
        matrix = self._view[name] if self._bars else self._view.daily(name)
        return matrix[:, self._columns].astype(np.float64, order="F", copy=False)

    @property
    def symbols(self) -> list[str]:
        return [self._view.panel.symbols[c] for c in self._own]

    @property
    def common(self) -> np.ndarray:
        return self._view.panel.common[self._own]

    @property
    def listed(self) -> np.ndarray:
        return self._view.panel.listed[:, self._own]


def compute(block: Block, view: View, params: Mapping[str, Any], state: np.ndarray | None = None) -> np.ndarray:
    """一個積木 → [K 棒, 標的] 的 C 順序矩陣（排名與權重為 float64，其餘為布林）。"""
    bars = block.kind == "entry"
    rows, count = (view.shape[0] if bars else len(view.panel.days)), view.shape[1]
    out = np.empty((rows, count), dtype=np.float64 if block.kind in ("ranking", "weight") else np.bool_)
    step = count if block.across else _BATCH
    given = {name: value for name, value in params.items() if not (block.kind == "ranking" and name == "order")}
    for start in range(0, count, max(step, 1)):
        stop = min(start + step, count)
        data = Data(view, start, stop, bars=bars)
        out[:, start:stop] = block.compute(data, given) if state is None else block.compute(data, given, state[:, start:stop])
    if block.kind == "ranking" and params["order"] == "low":
        np.negative(out, out=out)
    return out


@dataclass(frozen=True)
class Universe:
    """一個宇宙在一段期間內用得到的標的，以及逐日名單。"""

    key: Hashable
    columns: np.ndarray  # 面板欄號
    view: View  # 日資料
    member: np.ndarray  # [交易日, 標的]
    market: sim.Market

    def nbytes(self) -> int:
        return self.member.nbytes + (0 if self.view.columns is None else 12 * self.member.nbytes * 8)


@dataclass(frozen=True)
class Prepared:
    universe: Universe
    signals: sim.Signals
    settings: sim.Settings
    discount: float
    first: int
    last: int
    limits: tuple[np.ndarray, np.ndarray] | None = None  # （漲停價, 跌停價）；沒有開啟時不算

    def run(self, first: int | None = None, last: int | None = None) -> sim.Outcome:
        return sim.run(
            self.universe.market, self.signals, self.settings,
            self.first if first is None else first, self.last if last is None else last, discount=self.discount, limits=self.limits,
        )


class Evaluator:
    """一份面板的訊號計算；可由多條執行緒同時使用。"""

    def __init__(self, panel: Panel, cost_entries: list[dict], *, cache_bytes: int = _CACHE_BYTES) -> None:
        self.panel, self.cost_entries = panel, cost_entries
        self.ordinals = np.array([day.toordinal() for day in panel.days])
        # 成本表自 2008 年起，早於它的交易日不會被回測，費率留空即可
        first = min(entry["effective_from"] for entry in cost_entries)
        start = next((i for i, day in enumerate(panel.days) if day.isoformat() >= first), len(panel.days))
        rates = sim.cost_tables(cost_entries, panel.days[start:], list(CATEGORIES))
        self.commission, self.tax = (np.vstack([np.full((start, len(CATEGORIES)), np.nan), table]) for table in rates)
        self._universes = Cache(cache_bytes)
        self._signals = Cache(cache_bytes)

    def rows(self, start: str, end: str) -> tuple[int, int]:
        """回測期間 → 第一個與最後一個交易日的列號。"""
        iso = [day.isoformat() for day in self.panel.days]
        first = next((i for i, day in enumerate(iso) if day >= start), len(iso))
        last = next((i for i in range(len(iso) - 1, -1, -1) if iso[i] <= end), -1)
        if last - first < 1:
            raise StrategyError(f"{start}～{end} 之間的交易日不足 2 天（資料涵蓋 {iso[0]}～{iso[-1]}）")
        return first, last

    def universe(self, call: Mapping[str, Any], first: int, last: int, category: str | None = None) -> Universe:
        key = (json.dumps(call, sort_keys=True), first, last, category)
        return self._universes.get(key, lambda: self._universe(key, call, first, last, category), Universe.nbytes)

    def _universe(self, key: Hashable, call: Mapping[str, Any], first: int, last: int, category: str | None) -> Universe:
        panel = self.panel
        if call["block"] == "symbols":
            if missing := [s for s in call["params"]["symbols"] if panel.column(s) is None]:
                raise StrategyError(f"正本沒有這些代碼的日K：{'、'.join(missing)}")
        member = compute(REGISTRY[call["block"]], View(panel), call["params"])
        columns = np.flatnonzero((member[first : last + 1] & ~np.isnan(panel.close[first : last + 1])).any(axis=0))
        if not columns.size:
            raise StrategyError("這段期間沒有任何股票符合宇宙條件，或都沒有成交價")
        # 用到超過一半的標的時直接用整份面板，不複製
        whole = columns.size * 2 > len(panel.symbols)
        view = View(panel, None if whole else columns)
        if whole:
            columns = np.arange(len(panel.symbols))
        market = sim.Market(
            *(view.take(getattr(panel, name)) for name in ("open", "high", "low", "close", "factor", "final")),
            commission=self.commission,
            tax=self.tax,
            category=np.array([CATEGORIES.index(category or panel.categories[c]) for c in columns], dtype=np.int64),
        )
        return Universe(key, columns, view, np.ascontiguousarray(member[:, columns]), market)

    def _signal(self, universe: Universe, call: Mapping[str, Any], timeframe: str) -> np.ndarray:
        key = (universe.key, timeframe, json.dumps(call, sort_keys=True))
        view = universe.view
        if timeframe != "1d":
            view = self._signals.get((universe.key, timeframe), lambda: View(self.panel, view.columns, timeframe), lambda _: 0)

        def make() -> np.ndarray:
            matrix = compute(REGISTRY[call["block"]], view, call["params"])
            return view.expand(matrix) if timeframe != "1d" else matrix

        return self._signals.get(key, make, lambda matrix: matrix.nbytes)

    def _limits(self, universe: Universe) -> tuple[np.ndarray, np.ndarray]:
        def make() -> tuple[np.ndarray, np.ndarray]:
            panel, market = self.panel, universe.market
            at = {day: i for i, day in enumerate(panel.days)}
            column = {panel.symbols[c]: i for i, c in enumerate(universe.columns)}
            jumps = [(at[day], column[symbol]) for symbol, day in panel.jumps.select("symbol", "date").iter_rows() if symbol in column]
            return limits.limit_prices(
                panel.days, market.close, market.factor, universe.view.take(panel.listed), panel.common[universe.columns], jumps, panel.limits,
            )

        return self._signals.get((universe.key, "price_limits"), make, lambda pair: sum(m.nbytes for m in pair))

    def _atr(self, universe: Universe, n: int) -> np.ndarray:
        """復權價的平均真實區間；分批計算，全市場時不必同時留好幾份中間矩陣。"""

        def make() -> np.ndarray:
            view = universe.view
            out = np.empty((len(self.panel.days), view.shape[1]), order="F")
            for start in range(0, out.shape[1], _BATCH):
                data = Data(view, start, min(start + _BATCH, out.shape[1]), bars=False)
                out[:, start : start + _BATCH] = kernels.atr(data["high"], data["low"], data["close"], n)
            return out

        return self._signals.get((universe.key, "atr", n), make, lambda matrix: matrix.nbytes)

    def prepare(self, spec: Mapping[str, Any], first: int, last: int) -> Prepared:
        """`spec` 是 `blocks.check.resolve` 的結果。"""
        cost, execution, portfolio = spec["cost"], spec["execution"], spec["portfolio"]
        universe = self.universe(spec["universe"], first, last, cost.get("category_override"))
        state = self._signal(universe, spec["entry"], spec["timeframe"])
        allow = np.ones(state.shape, dtype=np.bool_)
        for call in spec["filters"]:
            allow &= self._signal(universe, call, "1d")
        leave = np.zeros(state.shape, dtype=np.bool_)
        rules: dict[str, Any] = {}
        for call in spec["exits"]:
            block = REGISTRY[call["block"]]
            if block.setting:
                rules |= {name: call["params"][param] for param, name in block.setting_names.items()}
            else:
                leave |= compute(block, universe.view, call["params"], state)
        risks = {name: self._atr(universe, rules.pop(f"{name}_days")) for name in ("atr_stop", "atr_trail") if name in rules}
        signals = sim.Signals(
            day=View(self.panel, timeframe=spec["timeframe"]).signal_days(),
            state=state.view(np.uint8),
            allow=allow.view(np.uint8),
            leave=leave.view(np.uint8),
            pool=universe.member.view(np.uint8),
            score=self._signal(universe, spec["ranking"], "1d") if spec["ranking"] else None,
            weight=self._signal(universe, spec["weight"], "1d") if spec.get("weight") else None,
            **risks,
        )
        settings = sim.Settings(
            capital_twd=spec["capital_twd"],
            max_positions=portfolio["max_positions"],
            max_weight=portfolio.get("max_weight") or 1.0,
            reentry=portfolio["reentry"],
            execution=execution["price"],
            lot=execution["lot"],
            slippage=execution["slippage_bps"] / 10_000,
            min_commission_twd=cost["min_commission_twd"],
            price_limits=execution["price_limits"],
            **rules,
        )
        pair = self._limits(universe) if execution["price_limits"] else None
        return Prepared(universe, signals, settings, cost["commission_discount"], first, last, pair)
