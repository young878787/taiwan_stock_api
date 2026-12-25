"""逐組回測：多條執行緒共用一份面板與訊號快取，結果與執行緒數無關。

一組參數的訊號只算一次，搜尋期與滾動驗證各段都是獨立的模擬：從空手與期初資金開始。
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from kstock.backtest import sim
from kstock.backtest.blocks.evaluate import Evaluator, Prepared
from kstock.backtest.optimize import space
from kstock.backtest.optimize.plan import Plan, Rows
from kstock.backtest.sim import metrics
from kstock.backtest.sim.core import NONE

Point = tuple[int, ...]
_CURVE = ("total_return", "annual_return", "sharpe", "sortino", "calmar", "max_drawdown")


@dataclass(frozen=True)
class Trial:
    point: Point
    search: dict[str, Any]
    trains: list[dict[str, Any]]  # 滾動驗證各段訓練期


@dataclass(frozen=True)
class Found:
    trials: list[Trial]  # 依列舉順序
    invalid: int
    stopped: bool


def score(evaluator: Evaluator, equity: np.ndarray, rows: Rows, capital: float, trades: np.ndarray, unfilled: np.ndarray) -> dict[str, Any]:
    """一段期間的指標（契約 `TrialMetrics`）。"""
    curve = metrics.curve_metrics(equity, evaluator.ordinals[rows[0] : rows[1] + 1], capital)
    orders = metrics.order_stats(trades, unfilled)
    return {**{name: curve[name] for name in _CURVE}, "profit_factor": orders["profit_factor"], "closed_trades": orders["closed_trades"]}


def simulate(evaluator: Evaluator, prepared: Prepared, rows: Rows) -> tuple[sim.Outcome, dict[str, Any]]:
    outcome = prepared.run(*rows)
    return outcome, score(evaluator, outcome.equity, rows, prepared.settings.capital_twd, outcome.trades, outcome.unfilled)


def liquidation_cost(prepared: Prepared, outcome: sim.Outcome, last: int) -> float:
    """把期末持倉全部賣掉的成本；滾動驗證換參數前要先出清。"""
    market, settings = prepared.universe.market, prepared.settings
    held = outcome.trades[outcome.trades["reason"] == NONE]
    if not held.size:
        return 0.0
    value = held["profit"] + held["entry_amount"] + held["entry_cost"]
    category = market.category[held["col"]]
    fee = np.maximum(settings.min_commission_twd, value * market.commission[last, category] * prepared.discount)
    return float((fee + value * (market.tax[last, category] + settings.slippage)).sum())


def eligible(result: Mapping[str, Any], objective: str, constraints: Mapping[str, Any]) -> bool:
    limit = constraints["max_drawdown"]
    return (
        result[objective] is not None
        and result["closed_trades"] >= constraints["min_trades"]
        and (limit is None or result["max_drawdown"] <= limit)
    )


def order(results: list[Mapping[str, Any]], objective: str, constraints: Mapping[str, Any]) -> list[int]:
    """由好到壞的位置：合格的在前，再依目標；同分依列舉順序，結果才可重現。"""

    def key(i: int) -> tuple:
        value = results[i][objective]
        return (not eligible(results[i], objective, constraints), value is None, -(value or 0.0), i)

    return sorted(range(len(results)), key=key)


def run_all(
    evaluator: Evaluator,
    document: Mapping[str, Any],
    plan: Plan,
    span: Rows,
    contracts_dir: Path,
    *,
    workers: int,
    progress: Callable[[int, int], None],
    stop: threading.Event,
) -> Found:
    """跑完全部組合；`stop` 設定後不再開始新的組合，已完成的保留。"""
    points = list(space.points(document))
    results: dict[int, Trial | None] = {}

    def one(point: Point) -> Trial | None:
        spec = space.candidate(document, point, contracts_dir)
        if spec is None:
            return None
        prepared = evaluator.prepare(spec, *span)
        return Trial(
            point,
            simulate(evaluator, prepared, plan.search)[1],
            [simulate(evaluator, prepared, window.train)[1] for window in plan.windows],
        )

    # 只排少量在前面：取消時不必等已經排進去的幾千組，記憶體也不會累積
    waiting, upcoming = {}, iter(enumerate(points))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="optimize") as pool:
        progress(0, len(points))
        while True:
            while len(waiting) < workers * 2 and not stop.is_set() and (item := next(upcoming, None)) is not None:
                waiting[pool.submit(one, item[1])] = item[0]
            if not waiting:
                break
            for future in wait(waiting, return_when=FIRST_COMPLETED).done:
                results[waiting.pop(future)] = future.result()
            progress(len(results), len(points))
    done = [results[i] for i in sorted(results)]
    return Found([trial for trial in done if trial is not None], sum(trial is None for trial in done), len(done) < len(points))
