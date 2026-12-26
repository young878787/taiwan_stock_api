"""V1：Numba 核心與參考實作逐筆、逐日相同——黃金樣本，加上 400 組隨機市場。"""

from __future__ import annotations

import json
import math
import random
from datetime import date

import numpy as np
import pytest
from portfolio_support import CONTRACTS, golden

import backtest_ref

from kstock.backtest import sim
from kstock.backtest.blocks import kernels
from kstock.backtest.sim import metrics
from kstock.backtest.sim.core import NONE, REASONS, UNFILLED
from kstock.backtest.sim.limits import limit_prices
from kstock.quality.price_jumps import load_price_limits

CATEGORIES = ["stock", "etf", "etn", "bond_etf"]
CLOSE = {"rel": 1e-9, "abs": 1e-6}


def _load(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


def _floats(columns: list[list]) -> np.ndarray:
    return np.asfortranarray([[np.nan if v is None else v for v in c] for c in columns], dtype=np.float64).T.copy(order="F")


def _flags(columns: list[list]) -> np.ndarray:
    return np.ascontiguousarray(np.array(columns, dtype=np.uint8).T)


def run_core(panel: dict, signals: dict, settings: dict) -> tuple[sim.Outcome, dict]:
    """參考實作的輸入格式 → 核心；回傳核心結果與同格式的摘要。"""
    days = [date.fromisoformat(d) for d in panel["sessions"]]
    commission, tax = sim.cost_tables(settings["costs"], days, CATEGORIES)
    market = sim.Market(
        **{name: _floats(panel[name]) for name in ("open", "high", "low", "close", "factor")},
        final=np.asfortranarray(np.array(panel["final"], dtype=np.bool_).T),
        commission=commission,
        tax=tax,
        category=np.array([CATEGORIES.index(c) for c in panel["categories"]]),
    )
    given = sim.Signals(
        day=np.array(signals["signal_day"], dtype=np.uint8),
        state=_flags(signals["entry"]),
        allow=_flags(signals["allow"]),
        leave=_flags(signals["exit"]),
        pool=_flags(signals["pool"]),
        score=np.ascontiguousarray(_floats(signals["score"])),
        weight=np.ascontiguousarray(_floats(signals["weight"])) if signals.get("weight") else None,
        **_risks(panel, settings),
    )
    names = ("capital_twd", "max_positions", "reentry", "execution", "lot", "slippage", "min_commission_twd", "stop_loss",
             "take_profit", "trailing_stop", "max_hold", "rank_out", "price_limits", "max_weight", *backtest_ref.CLOSE_EXITS, "profit_lock_trail", "stale_exit_gain", "time_exit_gain")
    chosen = sim.Settings(**{name: settings[name] for name in names})
    outcome = sim.run(market, given, chosen, 0, len(days) - 1, discount=settings["commission_discount"], limits=_limits(panel, days))
    capital = settings["capital_twd"]
    ordinals = np.array([d.toordinal() for d in days])
    return outcome, {
        "metrics": metrics.curve_metrics(outcome.equity, ordinals, capital),
        "orders": metrics.order_stats(outcome.trades, outcome.unfilled),
        "yearly": metrics.periods(days, outcome.equity, capital, monthly=False),
        "monthly": metrics.periods(days, outcome.equity, capital, monthly=True),
    }


def _risks(panel: dict, settings: dict) -> dict[str, np.ndarray]:
    """正式程式算的 ATR，要和參考實作相同。"""
    high, low, close = (_floats(panel[name]) * _floats(panel["factor"]) for name in ("high", "low", "close"))
    out = {}
    for name in ("atr_stop", "atr_trail"):
        if settings[name] is not None:
            out[name] = kernels.atr(high, low, close, settings[f"{name}_days"])
            np.testing.assert_allclose(out[name], _floats(backtest_ref.average_true_range(panel, settings[f"{name}_days"])), rtol=1e-9, atol=1e-9)
    return out


def _limits(panel: dict, days: list[date]) -> tuple[np.ndarray, np.ndarray]:
    """核心自己算的漲跌停價，每一格都要和參考實作相同。"""
    jumps = [(panel["sessions"].index(a["date"]), panel["symbols"].index(a["symbol"])) for a in panel["anomalies"]]
    pair = limit_prices(
        days, _floats(panel["close"]), _floats(panel["factor"]), _flags(panel["listed"]) != 0, np.array(panel["common"]), jumps, load_price_limits(CONTRACTS),
    )
    for got, name in zip(pair, ("limit_up", "limit_down"), strict=True):
        np.testing.assert_array_equal(got, _floats(panel[name]))
    return pair


def _same(got, want, where: str) -> None:
    if isinstance(want, dict):
        assert set(got) == set(want), where
        for key in want:
            _same(got[key], want[key], f"{where}.{key}")
    elif isinstance(want, list):
        assert len(got) == len(want), where
        for i, (a, b) in enumerate(zip(got, want, strict=True)):
            _same(a, b, f"{where}[{i}]")
    elif isinstance(want, float):
        assert got == pytest.approx(want, **CLOSE), where
    else:
        assert got == want, where


def check(panel: dict, outcome: sim.Outcome, summary: dict, expected: dict) -> None:
    np.testing.assert_allclose(outcome.equity, expected["equity"], rtol=1e-10)
    np.testing.assert_allclose(outcome.cash, expected["cash"], rtol=1e-10, atol=1e-4)
    np.testing.assert_allclose(outcome.largest, expected["largest"], rtol=1e-10, atol=1e-6)
    np.testing.assert_allclose(outcome.cash + outcome.holding, outcome.equity, rtol=1e-12)
    sessions, symbols = panel["sessions"], panel["symbols"]
    assert outcome.trades.size == len(expected["trades"])
    for row, want in zip(outcome.trades, expected["trades"], strict=True):
        closed = row["reason"] != NONE
        got = {
            "symbol": symbols[row["col"]],
            "signal_date": sessions[row["signal_row"]],
            "entry_date": sessions[row["entry_row"]],
            "exit_date": sessions[row["exit_row"]] if closed else None,
            "exit_reason": REASONS[row["reason"]] if closed else None,
        }
        assert got == {key: want[key] for key in got}
        for name in ("entry_price", "entry_shares", "entry_amount", "entry_cost", "last_price"):
            assert row[name] == pytest.approx(want[name], **CLOSE), name
        assert row["delayed"] == want["delayed"]
        assert row["profit"] == pytest.approx(want["net_profit_twd"], rel=1e-9, abs=1e-4)
        if closed:
            for name in ("exit_price", "exit_shares", "exit_amount"):
                assert row[name] == pytest.approx(want[name], **CLOSE), name
            assert row["exit_commission"] + row["exit_tax"] == pytest.approx(want["exit_cost"], **CLOSE)
    missed = [{"date": sessions[u["row"]], "symbol": symbols[u["col"]], "reason": UNFILLED[u["reason"]]} for u in outcome.unfilled]
    assert missed == expected["unfilled"]
    for name, value in summary.items():
        _same(value, expected[name], name)


@pytest.mark.parametrize("name", list(golden()))
def test_golden_cases(name):
    case = golden()[name]
    panel = backtest_ref.prepare({**case["market"], "limits": _load("price_limits.json")})
    settings = {**case["settings"], "costs": _load("cost_schedule.json")["entries"]}
    outcome, summary = run_core(panel, case["signals"], settings)
    check(panel, outcome, summary, case["expected"])


def _random_market(rng: random.Random, sessions: list[str]) -> tuple[dict, dict]:
    """停牌、下市、除權息、跳空、漲跌停與低價股都會出現的小型市場。"""
    days, count, table = len(sessions), rng.randint(1, 9), _load("price_limits.json")
    panel = {"sessions": sessions, "symbols": [f"{1101 + j}" for j in range(count)], "categories": [], "final": [], "listed": [], "anomalies": []}
    prices: dict[str, list] = {name: [] for name in ("open", "high", "low", "close", "factor")}
    for _ in range(count):
        panel["categories"].append(rng.choice(CATEGORIES))
        price, factor, columns = rng.choice([8.0, 45.0, 300.0, 2500.0]), 1.0, {name: [] for name in prices}
        first, last = rng.choice([0, 0, 10]), rng.choice([days - 1, days - 1, days - 30, days - 45])
        final, listed = [False] * days, [first <= t <= last for t in range(days)]
        for t in range(days):
            if rng.random() < 0.03:
                factor, price = factor * 1.25, price / 1.25
            columns["factor"].append(factor)
            if not first <= t <= last or (rng.random() < 0.06 and t != last):
                for name in ("open", "high", "low", "close"):
                    columns[name].append(None)
                listed[t] = listed[t] and rng.random() < 0.5  # 停牌沒有這一列；沒成交有
                continue
            opened = price * (1 + rng.gauss(0, 0.02))
            if t and columns["close"][-1] is not None and rng.random() < 0.3:  # 開在漲停或跌停，有些一路鎖到收盤
                before, after = columns["factor"][-2:]
                opened = rng.choice(backtest_ref.limit_pair(table, sessions[t], columns["close"][-1], before, after))
                if rng.random() < 0.6:
                    price = opened
                    for name in ("open", "high", "low", "close"):
                        columns[name].append(opened)
                    continue
            price = max(1.0, opened * (1 + rng.gauss(0, 0.03)))
            values = (opened, max(opened, price) * (1 + rng.random() * 0.03), min(opened, price) * (1 - rng.random() * 0.03), price)
            for name, value in zip(("open", "high", "low", "close"), values, strict=True):
                columns[name].append(round(value, 2))
        final[last] = days - 1 - last >= backtest_ref.DELISTED_AFTER
        panel["final"].append(final)
        panel["listed"].append(listed)
        for name, values in columns.items():
            prices[name].append(values)
    panel["common"] = [category == "stock" for category in panel["categories"]]
    panel |= prices
    panel |= backtest_ref.limit_prices(panel, table)

    def flags(chance: float, sticky: float = 0.0) -> list[list[int]]:
        grid = []
        for _ in range(count):
            state, column = False, []
            for _ in range(days):
                state = state if rng.random() < sticky else rng.random() < chance
                column.append(int(state))
            grid.append(column)
        return grid

    tied = rng.random() < 0.3
    signals = {
        "signal_day": [int(rng.random() < 0.3) for _ in range(days)] if rng.random() < 0.3 else [1] * days,
        "entry": flags(0.5, 0.8),
        "allow": flags(0.85),
        "exit": flags(0.08),
        "pool": flags(0.95),
        "score": [[None if rng.random() < 0.05 else float(rng.randint(0, 3)) if tied else rng.random() for _ in range(days)] for _ in range(count)],
    }
    return panel, signals


@pytest.mark.parametrize("batch", range(10))
def test_random_markets(batch):
    """400 組（每批 40 組）：設定也隨機；固定種子，失敗可重現。"""
    sessions = golden()["commission_and_tax"]["market"]["sessions"]
    start = date.fromisoformat(sessions[0]).toordinal()
    sessions = [date.fromordinal(start + i).isoformat() for i in range(90)]
    costs = _load("cost_schedule.json")["entries"]
    trades, seen = 0, dict.fromkeys(("limit_up", "delayed", "stop_delayed", "judged_delayed", "weighted_limit_up", "weighted_delayed", "capped"), 0)
    reasons: set[str] = set()
    for case in range(40):
        rng = random.Random(1000 * batch + case)
        panel, signals = _random_market(rng, sessions)
        settings = {
            "capital_twd": rng.choice([20_000.0, 300_000.0, 5_000_000.0]),
            "max_positions": rng.choice([1, 2, 3, 6]),
            "reentry": rng.choice(["after_reset", "immediate"]),
            "execution": rng.choice(["next_open", "next_close", "same_close"]),
            "lot": rng.choice([1, 1, 1000]),
            "slippage": rng.choice([0.0, 0.001]),
            "commission_discount": rng.choice([1.0, 0.28]),
            "min_commission_twd": rng.choice([0.0, 20.0]),
            "stop_loss": rng.choice([None, 0.04]),
            "take_profit": rng.choice([None, 0.06]),
            "trailing_stop": rng.choice([None, 0.05]),
            "max_hold": rng.choice([None, 1, 7]),
            "rank_out": rng.choice([None, 1, 3]),
            "price_limits": rng.random() < 0.6,
            "max_weight": rng.choice([1.0, 1.0, 0.15, 0.4]),
            "atr_stop": rng.choice([None, None, 1.0, 2.0]),
            "atr_stop_days": rng.choice([1, 3, 10]),
            "breakeven": rng.choice([None, 0.03, 0.08]),
            "profit_lock": rng.choice([None, None, 0.08]),
            "profit_lock_trail": 0.04,
            "atr_trail": rng.choice([None, None, 1.0, 2.0]),
            "atr_trail_days": rng.choice([2, 5]),
            "stale_exit": rng.choice([None, None, 3]),
            "stale_exit_gain": 0.06,
            "time_exit": rng.choice([None, None, 5]),
            "time_exit_gain": rng.choice([0.0, 0.02]),
            "costs": costs,
        }
        if rng.random() < 0.5:  # 有一半的情況不讓其他出場搶先，才碰得到收盤判斷的出場
            settings |= dict.fromkeys(("stop_loss", "take_profit", "trailing_stop", "max_hold", "rank_out"))
            settings["price_limits"] = True
            signals["exit"] = [[0] * len(sessions) for _ in signals["exit"]]
        if rng.random() < 0.5:
            signals["weight"] = [[rng.choice([None, 0.0, -1.0, 0.5, 1.0, 3.0, rng.random() * 2]) for _ in sessions] for _ in signals["entry"]]
        outcome, summary = run_core(panel, signals, settings)
        assert outcome.cash.min() >= -1e-6
        expected = backtest_ref.simulate(panel, signals, settings)
        expected |= backtest_ref.summarise(panel, expected, settings["capital_twd"])
        check(panel, outcome, summary, expected)
        trades += len(expected["trades"])
        seen["limit_up"] += expected["orders"]["unfilled_limit_up"]
        seen["delayed"] += expected["orders"]["delayed_limit_down"]
        seen["stop_delayed"] += sum(t["delayed"] > 0 and t["exit_reason"] in ("stop_loss", "trailing_stop") for t in expected["trades"])
        seen["judged_delayed"] += sum(t["delayed"] > 0 and t["exit_reason"] in backtest_ref.CLOSE_EXITS for t in expected["trades"])
        if "weight" in signals and settings["price_limits"]:
            seen["weighted_limit_up"] += expected["orders"]["unfilled_limit_up"]
            seen["weighted_delayed"] += expected["orders"]["delayed_limit_down"]
        seen["capped"] += len(expected["trades"]) if "weight" in signals and settings["max_weight"] < 1.0 / settings["max_positions"] else 0
        reasons |= {t["exit_reason"] for t in expected["trades"]}
        # V3：記帳守恆
        assert math.fsum(outcome.trades["profit"]) == pytest.approx(outcome.equity[-1] - settings["capital_twd"], abs=0.01)
    assert trades > 100
    assert all(seen.values()), seen  # 每一批都真的碰到漲停沒買到、跌停延後、停損與保本等出場遇到跌停
    assert reasons >= {*backtest_ref.CLOSE_EXITS, "signal", "max_hold"}, reasons


def test_cost_schedule_must_cover_the_period():
    entry = {"category": "stock", "effective_from": "2020-01-01", "effective_to": None, "commission_rate": 0.001425, "sell_tax_rate": 0.003}
    with pytest.raises(sim.CostError):
        sim.cost_tables([entry], [date(2019, 12, 31), date(2020, 1, 1)], ["stock"])
