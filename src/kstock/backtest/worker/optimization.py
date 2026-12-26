"""最佳化工作：搜尋 → 最佳組合的保留期 → 滾動驗證 → 檢定 → `optimize_result` 契約內容。"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from kstock.backtest import sim
from kstock.backtest.blocks.check import load_catalog
from kstock.backtest.blocks.evaluate import Evaluator, Prepared, StrategyError
from kstock.backtest.optimize import search, space, stats
from kstock.backtest.optimize.plan import MIN_ROWS, Plan, Rows, split
from kstock.backtest.sim import metrics
from kstock.backtest.worker.notes import limitations
from kstock.backtest.worker.report import applied_costs, benchmark_equity, filled


@dataclass(frozen=True)
class Report:
    result: dict[str, Any]
    summary: dict[str, Any]


class _Job:
    def __init__(self, evaluator: Evaluator, document: Mapping[str, Any], contracts_dir: Path) -> None:
        self.evaluator, self.document, self.contracts_dir = evaluator, document, contracts_dir
        self.objective, self.constraints = document["objective"], document["constraints"]
        self.panel = evaluator.panel
        period = document["base"]["period"]
        self.span: Rows = evaluator.rows(period["start"], period["end"])
        plan = split(self.panel.days, *self.span, document["validation"])
        if plan is None:
            raise StrategyError(f"扣掉保留期後，實際有資料的搜尋期不到 {MIN_ROWS} 個交易日；請拉長期間或縮短保留期")
        self.plan: Plan = plan

    def dates(self, rows: Rows) -> dict[str, str]:
        return {"start": self.panel.days[rows[0]].isoformat(), "end": self.panel.days[rows[1]].isoformat()}

    def prepared(self, trial: search.Trial) -> tuple[dict[str, Any], Prepared]:
        spec = space.candidate(self.document, trial.point, self.contracts_dir)
        return spec, self.evaluator.prepare(spec, *self.span)

    def benchmark(self, rows: Rows, capital: float = 1.0) -> np.ndarray | None:
        return benchmark_equity(self.panel, *rows, capital)

    def benchmark_annual(self, rows: Rows) -> float | None:
        raw = self.benchmark(rows)
        if raw is None:
            return None
        return metrics.curve_metrics(filled(raw), self.evaluator.ordinals[rows[0] : rows[1] + 1], 1.0)["annual_return"]

    def pick(self, results: list[dict[str, Any]]) -> int | None:
        """符合條件的最佳位置；全部不合格時為 None。"""
        best = search.order(results, self.objective, self.constraints)[0]
        return best if search.eligible(results[best], self.objective, self.constraints) else None

    def walk_forward(self, trials: list[search.Trial]) -> dict[str, Any] | None:
        """各段用訓練期選出的參數跑測試期，接成一條期初為 1 的曲線；段末計入全部出清的成本。"""
        windows = self.plan.windows
        if not windows:
            return None
        rows, pieces, traded, level = [], [], [], 1.0
        for i, window in enumerate(windows):
            results = [trial.trains[i] for trial in trials]
            chosen = self.pick(results)
            raw = self.benchmark(window.test)
            row = {
                "train": self.dates(window.train),
                "test": self.dates(window.test),
                "params": None,
                "train_objective": None,
                "test_return": 0.0,
                "test_benchmark_return": None if raw is None else float(raw[-1]) - 1.0,
                "test_closed_trades": 0,
            }
            curve = np.ones(window.test[1] - window.test[0] + 1)  # 沒有合格的組合就空手
            if chosen is not None:
                _, prepared = self.prepared(trials[chosen])
                outcome = prepared.run(*window.test)
                equity = outcome.equity.copy()
                equity[-1] -= search.liquidation_cost(prepared, outcome, window.test[1])
                curve = equity / prepared.settings.capital_twd
                traded.append(outcome.trades)
                row |= {
                    "params": space.params_at(self.document, trials[chosen].point),
                    "train_objective": results[chosen][self.objective],
                    "test_return": float(curve[-1]) - 1.0,
                    "test_closed_trades": int((outcome.trades["reason"] != sim.core.NONE).sum()),
                }
            pieces.append(curve * level)
            level *= float(curve[-1])
            rows.append(row)
        whole = (windows[0].test[0], windows[-1].test[1])
        equity = np.concatenate(pieces)
        trades = np.concatenate(traded) if traded else np.empty(0, sim.core.TRADE_DTYPE)
        raw = self.benchmark(whole)
        return {
            "windows": rows,
            "metrics": search.score(self.evaluator, equity, whole, 1.0, trades, np.empty(0, sim.core.UNFILLED_DTYPE)),
            "benchmark_annual_return": self.benchmark_annual(whole),
            "curve": {
                "date": [day.isoformat() for day in self.panel.days[whole[0] : whole[1] + 1]],
                "equity": equity.tolist(),
                "benchmark": [None] * equity.size if raw is None else [None if np.isnan(v) else float(v) for v in raw],
            },
        }

    def notes(self, found: search.Found, planned: int, best: search.Trial | None) -> list[str]:
        """最佳化特有的限制在前，後面接最佳組合（沒有就用原設定）在整段期間的資料限制。"""
        document, plan = self.document, self.plan
        out = ["主結論看保留期與滾動驗證；搜尋期內的數字是從很多組裡挑出來的，一定偏高。"]
        combinations = space.total(document)
        if planned < combinations:
            out.append(f"隨機搜尋：{combinations:,} 組裡抽了 {planned:,} 組（種子 {document['seed']}）。")
        if found.stopped:
            out.append("中途取消：只用已完成的組合，最佳組合可能不同。")
        if best is None:
            out.append("沒有任何一組符合條件（最少交易筆數、最大回撤），所以沒有最佳組合；請放寬條件或拉長期間。")
        if plan.holdout is None:
            out.append("沒有設定保留期，最佳組合沒有做樣本外驗證。")
        else:
            out.append("保留期看過一次就不再是全新的資料：依結果回頭改參數再看，等於把它用掉。查看次數只算還保存著的紀錄。")
        if plan.windows:
            out.append("滾動驗證：每段從空手開始、段末計入全部出清的成本；各段都要符合同樣的條件，沒有合格的組合時該段空手。")
        elif document["validation"]["walk_forward"]:
            out.append("搜尋期不夠長，切不出滾動驗證的任何一段。")
        out.append("折減後 Sharpe 把每一組當成獨立試驗，參數相近、或搜尋範圍含明顯很差的組合時偏保守；它只檢定這一次搜尋，之前試過的不算在內。")

        spec = self.prepared(best)[0] if best else document["base"]
        prepared = self.evaluator.prepare(spec, *self.span)
        trades, columns = prepared.run().trades, prepared.universe.columns
        days = self.panel.days[self.span[0] : self.span[1] + 1]
        override = spec["cost"].get("category_override")
        used = {override or self.panel.categories[columns[c]] for c in np.unique(trades["col"])}
        costs = applied_costs(self.evaluator.cost_entries, used, days, spec)
        return out + limitations(
            self.panel, spec, load_catalog(self.contracts_dir), days, trades, columns, costs,
            member=prepared.universe.member[self.span[0] : self.span[1] + 1] != 0, first=self.span[0],
            benchmark=self.benchmark(self.span), limits=prepared.limits, searched=True,
        )


def optimize(
    evaluator: Evaluator,
    document: Mapping[str, Any],
    contracts_dir: Path,
    progress: Callable[[int, int, str], None],
    stop: threading.Event,
    *,
    workers: int,
) -> Report | None:
    """`document` 是 `resolve_optimization` 的結果；取消時一組都沒完成則回 None。"""
    job = _Job(evaluator, document, contracts_dir)
    objective = job.objective
    found = search.run_all(
        evaluator, document, job.plan, job.span, contracts_dir,
        workers=workers, progress=lambda done, total: progress(done, total, "逐組回測"), stop=stop,
    )
    planned = len(found.trials) + found.invalid if not found.stopped else sum(1 for _ in space.points(document))
    if not found.trials:
        if found.stopped:
            return None
        raise StrategyError("每一組參數都互相矛盾，沒有可以執行的組合")
    progress(planned, planned, "樣本外驗證")

    trials, results = found.trials, [trial.search for trial in found.trials]
    ranked = search.order(results, objective, job.constraints)
    chosen = job.pick(results)
    best = trials[chosen] if chosen is not None else None
    document_best = deflated = steady = holdout = None
    net_profit = None
    if best is not None:
        spec, prepared = job.prepared(best)
        capital = prepared.settings.capital_twd
        equity = prepared.run(*job.plan.search).equity
        deflated = stats.deflated_sharpe(
            np.diff(equity) / equity[:-1], [r["sharpe"] for r in results if r["sharpe"] is not None]
        )
        ordered = [not isinstance(item["values"][0], str | bool) for item in document["space"]]
        around = [t.search[objective] for t in trials if stats.neighbours(best.point, t.point, ordered)]
        steady = stats.stability(best.search[objective], [value for value in around if value is not None])
        if job.plan.holdout:
            outcome, holdout = search.simulate(evaluator, prepared, job.plan.holdout)
            net_profit = float(outcome.equity[-1]) - capital
        document_best = {
            "params": space.params_at(document, best.point),
            "spec": spec,
            "in_sample": best.search,
            "holdout": holdout,
            "holdout_benchmark": job.benchmark_annual(job.plan.holdout) if job.plan.holdout else None,
        }

    result = {
        "schema_version": 1,
        "data_version": evaluator.panel.data_version,
        "spec_hash": space.optimization_hash(document),
        "objective": objective,
        "partial": found.stopped,
        "planned": planned,
        "completed": len(trials),
        "invalid": found.invalid,
        "periods": {"search": job.dates(job.plan.search), "holdout": job.dates(job.plan.holdout) if job.plan.holdout else None},
        "axes": [vars(axis) for axis in space.axes(document, contracts_dir)],
        "trials": [
            {
                "rank": place + 1,
                "params": space.params_at(document, trials[i].point),
                "objective": results[i][objective],
                "eligible": search.eligible(results[i], objective, job.constraints),
                "metrics": results[i],
            }
            for place, i in enumerate(ranked)
        ],
        "best": document_best,
        "walk_forward": job.walk_forward(trials),
        "deflated_sharpe": deflated,
        "stability": steady,
        "holdout_views": 1 if job.plan.holdout else 0,
        "limitations": job.notes(found, planned, best),
    }
    shown = holdout or {}
    summary = {
        "net_profit_twd": net_profit,
        **{name: shown.get(name) for name in ("total_return", "annual_return", "sharpe", "max_drawdown", "closed_trades")},
        "trials": len(trials),
    }
    return Report(result, summary)
