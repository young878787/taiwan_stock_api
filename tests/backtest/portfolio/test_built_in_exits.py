"""收盤判斷的內建出場（B24）：和下游配方 `track()` 逐筆相同、保本線、清空出場設定、ATR 不看未來。"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from functools import cache

import numpy as np
import pytest
from portfolio_market import seed_everything
from portfolio_support import CONTRACTS, make_settings

import backtest_ref

from kstock.backtest import sim
from kstock.backtest.blocks import kernels
from kstock.backtest.blocks.base import REGISTRY
from kstock.backtest.blocks.check import BLOCKING_EXITS
from kstock.backtest.panel.build import load_panel
from kstock.backtest.sim import core, runner
from kstock.backtest.strategy.guard import truncated
from kstock.backtest.worker.engine import Engine

COSTS = json.loads((CONTRACTS / "cost_schedule.json").read_text(encoding="utf-8"))["entries"]
FEE, TAX = 0.001425, 0.003
ACTUAL_COST = (1.0 + FEE) / (1.0 - FEE - TAX) - 1.0


def track(
    event, opened, high, close, *,
    cost=0.008, atr=None, stop_atr=None, trail_atr=None, protect_at=None, lock_at=None, lock_trail=None,
    stale_days=None, stale_gain=0.05, time_stop=None, time_gain=0.0,
):
    """下游 `quant-agent-org` 的出場配方（2026-12-26）。只改兩處：`cost` 由呼叫端給實際費率、`held` 把停牌日也算進去。"""
    days, count = close.shape
    entries, exits = np.zeros((days, count), dtype=bool), np.zeros((days, count), dtype=bool)
    waiting, holding = np.zeros(count, dtype=bool), np.zeros(count, dtype=bool)
    paid, peak, risk = np.full(count, np.nan), np.full(count, np.nan), np.full(count, np.nan)
    held = np.zeros(count)
    for t in range(days):
        priced = ~np.isnan(close[t])
        filled = waiting & priced & ~np.isnan(opened[t])
        paid = np.where(filled, opened[t], paid)
        peak = np.where(filled, opened[t], peak)
        held = np.where(filled, 0, held)
        holding, waiting = holding | filled, waiting & ~filled
        active = holding & priced
        peak = np.where(active, np.fmax(peak, high[t]), peak)
        price, safe, best = close[t], paid * (1.0 + cost), peak / paid - 1.0
        leave = np.zeros(count, dtype=bool)
        if stop_atr is not None:
            leave |= price <= paid - stop_atr * risk
        if trail_atr is not None:
            leave |= price <= peak - trail_atr * atr[t]
        if protect_at is not None:
            leave |= (best >= protect_at) & (price <= safe)
        if lock_at is not None:
            leave |= (best >= lock_at) & (price <= peak * (1.0 - lock_trail))
        if stale_days is not None:
            leave |= (held >= stale_days) & (best < stale_gain) & (price >= safe)
        if time_stop is not None:
            leave |= (held >= time_stop) & (price < paid * (1.0 + time_gain))
        leave &= active
        exits[t] = leave
        take = event[t] & priced & ~holding & ~waiting
        entries[t] = take
        if atr is not None:
            risk = np.where(take, atr[t], risk)
        waiting |= take
        holding = holding & ~leave
        held = held + 1
    return entries, exits


# 內建設定 → `track()` 的寫法
RECIPES = {
    "atr_stop": ({"atr_stop": 2.0}, {"stop_atr": 2.0}),
    "breakeven": ({"breakeven": 0.06}, {"protect_at": 0.06}),
    "profit_lock": ({"profit_lock": 0.10, "profit_lock_trail": 0.05}, {"lock_at": 0.10, "lock_trail": 0.05}),
    "atr_trail": ({"atr_trail": 3.0}, {"trail_atr": 3.0}),
    "stale_exit": ({"stale_exit": 12, "stale_exit_gain": 0.06}, {"stale_days": 12, "stale_gain": 0.06}),
    "time_exit": ({"time_exit": 15, "time_exit_gain": 0.02}, {"time_stop": 15, "time_gain": 0.02}),
}


@cache
def _market(seed: int, days: int = 900, count: int = 20) -> tuple[sim.Market, np.ndarray]:
    """有停牌與除權息的隨機市場；回傳行情與進場事件。"""
    rng = random.Random(seed)
    grid = {name: np.full((days, count), np.nan, order="F") for name in ("open", "high", "low", "close")}
    factor = np.ones((days, count), order="F")
    for j in range(count):
        price, adjust, halted = rng.uniform(20, 300), 1.0, 0
        for t in range(days):
            if rng.random() < 0.02:
                adjust, price = adjust * 1.05, price / 1.05
            factor[t, j] = adjust
            halted = halted - 1 if halted else rng.choice([0] * 60 + [3, 8])
            if halted:
                continue
            opened = price * (1 + rng.gauss(0, 0.008))
            price = opened * (1 + rng.gauss(0.0005, 0.018))
            top, bottom = max(opened, price) * (1 + rng.random() * 0.012), min(opened, price) * (1 - rng.random() * 0.012)
            for name, value in zip(grid, (opened, top, bottom, price), strict=True):
                grid[name][t, j] = value
    sessions = [date(2020, 1, 1) + timedelta(days=t) for t in range(days)]
    commission, tax = sim.cost_tables(COSTS, sessions, ["stock"])
    market = sim.Market(**grid, factor=factor, final=np.zeros((days, count), dtype=np.bool_, order="F"), commission=commission, tax=tax,
                        category=np.zeros(count, dtype=np.int64))
    events = np.array([[rng.random() < 0.08 for _ in range(count)] for _ in range(days)])
    return market, events


def _trades(market: sim.Market, entry: np.ndarray, leave: np.ndarray, atr: np.ndarray, **exits) -> np.ndarray:
    ones = np.ones(entry.shape, dtype=np.uint8)
    signals = sim.Signals(ones[:, 0].copy(), entry.astype(np.uint8), ones, leave.astype(np.uint8), ones, atr_stop=atr, atr_trail=atr)
    # 名額是檔數的 4 倍：其他持股大漲時也有現金可買，兩邊的差異只會來自出場規則
    settings = sim.Settings(1e9, 4 * entry.shape[1], reentry="immediate", min_commission_twd=0.0, **exits)
    return sim.run(market, signals, settings, 0, entry.shape[0] - 1).trades


@pytest.mark.parametrize("names", [*([name] for name in RECIPES), list(RECIPES)], ids=[*RECIPES, "all"])
@pytest.mark.parametrize("seed", range(3))
def test_built_in_exits_equal_track(names, seed):
    """進出日與成交價逐筆相同（V6）；滑價 0、條件還在就能再買、名額與資金足夠。"""
    market, events = _market(seed)
    opened, high, low, close = (getattr(market, name) * market.factor for name in ("open", "high", "low", "close"))
    atr = kernels.atr(high, low, close, 10)
    mine, theirs = {}, {}
    for name in names:
        mine |= RECIPES[name][0]
        theirs |= RECIPES[name][1]
    entries, exits = track(events, opened, high, close, cost=ACTUAL_COST, atr=atr, **theirs)
    built_in = _trades(market, events, np.zeros(events.shape), atr, **mine)
    recipe = _trades(market, entries, exits, atr)
    assert built_in.size == recipe.size > 40
    for column in ("col", "signal_row", "entry_row", "exit_row", "entry_price", "exit_price"):
        np.testing.assert_array_equal(built_in[column], recipe[column], err_msg=column)
    sold = built_in[built_in["exit_row"] >= 0]
    assert sold.size > 15 and {core.REASONS[r] for r in sold["reason"]} == set(names)


@pytest.mark.parametrize(("last", "sold"), [(100.60, False), (100.58, True)])
def test_the_breakeven_line_includes_the_actual_costs(last, sold):
    """買價 100、手續費六折、滑價 0：保本線是 100 ×（1＋0.000855）÷（1−0.000855−0.003）＝100.473；不打折是 100.587。"""
    prices = np.array([[100.0], [100.0], [115.0], [last], [last]])
    days = [date(2020, 3, 2) + timedelta(days=t) for t in range(5)]
    commission, tax = sim.cost_tables(COSTS, days, ["stock"])
    grid = np.asfortranarray(prices)
    market = sim.Market(grid, grid, grid, grid, np.ones_like(grid), np.zeros((5, 1), dtype=np.bool_, order="F"), commission, tax, np.zeros(1, dtype=np.int64))
    entry = np.array([[1], [0], [0], [0], [0]])
    (trade,) = _trades(market, entry, np.zeros((5, 1)), grid, breakeven=0.10)
    assert trade["exit_row"] == (4 if sold else -1)
    ones = np.ones((5, 1), dtype=np.uint8)
    signals = sim.Signals(ones[:, 0].copy(), entry.astype(np.uint8), ones, ones * 0, ones)
    cheaper = sim.run(market, signals, sim.Settings(1e9, 1, min_commission_twd=0.0, breakeven=0.10), 0, 4, discount=0.6)
    assert cheaper.trades[0]["exit_row"] == -1  # 100.58 高於六折的保本線


def test_every_list_of_exits_agrees():
    """新增出場時漏改其中一處就會默默失效。"""
    names = {name for block in REGISTRY.values() for name in block.setting_names.values()}
    assert set(runner.EXITS) == names - {"atr_stop_days", "atr_trail_days"}  # ATR 天數在算矩陣時用掉
    assert set(backtest_ref.BLOCKING) == BLOCKING_EXITS == {name for i, name in enumerate(core.REASONS) if core._blocks(i)}
    cleared = sim.Settings(1e6, 1, stop_loss=0.1, atr_stop=2.0, time_exit=3, time_exit_gain=0.0, price_limits=True).without_exits()
    assert cleared == sim.Settings(1e6, 1, price_limits=True)


def test_atr_is_unchanged_when_the_panel_is_truncated(tmp_path):
    """ATR 只看當天以前；用含息復權價，分批計算與一次算完相同。"""
    settings = make_settings(tmp_path)
    seed_everything(settings)
    whole = Engine(settings).evaluator()
    panel = load_panel(settings)
    call, end = {"block": "all_common", "params": {}}, 150
    full = whole.universe(call, 0, len(panel.days) - 1)
    expected = kernels.atr(*(full.view.daily(name) for name in ("high", "low", "close")), 20)
    np.testing.assert_array_equal(whole._atr(full, 20), expected)
    short = type(whole)(truncated(panel, end), whole.cost_entries)
    part = short.universe(call, 0, end - 1)
    codes = [short.panel.symbols[c] for c in part.columns]
    own = [[whole.panel.symbols[c] for c in full.columns].index(code) for code in codes]
    np.testing.assert_array_equal(short._atr(part, 20), expected[:end][:, own])
    assert np.isfinite(expected[:end]).sum() > 1000
