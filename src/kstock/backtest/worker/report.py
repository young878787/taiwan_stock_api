"""模擬結果 → `backtest_result`、`backtest_trades` 契約內容。金額為元，一律已扣成本。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from kstock.backtest import sim
from kstock.backtest.blocks.check import load_catalog, spec_hash, universe_label
from kstock.backtest.blocks.evaluate import Evaluator, Prepared
from kstock.backtest.panel import Panel
from kstock.backtest.sim import metrics
from kstock.backtest.sim.core import NONE, REASONS
from kstock.backtest.worker.notes import limitations

_YEAR_STARTS_BY = 10  # 1 月 10 日以前開始、12 月 28 日以後結束，視為完整年度
_YEAR_ENDS_BY = 28


@dataclass(frozen=True)
class Report:
    result: dict[str, Any]
    trades: dict[str, list]
    summary: dict[str, Any]


def _optional(value: float, present: bool) -> float | None:
    return float(value) if present else None


# ---------------------------------------------------------------- 對照


def benchmark_equity(panel: Panel, first: int, last: int, capital: float) -> np.ndarray | None:
    """大盤含息指數換算成同樣的期初資金；缺日為 NaN。頭尾缺值或缺太多就從缺，不以其他指數替代。"""
    index = panel.benchmark[first : last + 1]
    missing = np.isnan(index)
    if missing[0] or missing[-1] or missing.sum() > max(1, index.size // 100):
        return None
    return index / index[0] * capital


def filled(values: np.ndarray) -> np.ndarray:
    """缺日沿用前一日。第一格一定有值。"""
    at = np.maximum.accumulate(np.where(np.isnan(values), 0, np.arange(values.size)))
    return values[at]


def buy_and_hold(prepared: Prepared) -> np.ndarray:
    """同一檔、同樣成交時點與成本，一開始就買進、不賣出。"""
    shape = prepared.signals.state.shape
    always, never = np.ones(shape, dtype=np.uint8), np.zeros(shape, dtype=np.uint8)
    signals = replace(prepared.signals, day=np.ones(shape[0], dtype=np.uint8), state=always, allow=always, leave=never, pool=always, score=None, weight=None)
    settings = replace(prepared.settings.without_exits(), max_positions=1, max_weight=1.0)
    return replace(prepared, signals=signals, settings=settings).run().equity


# ---------------------------------------------------------------- 分年、分月、各檔


def _partial(year: int, own: list[date], calendar: list[date]) -> bool:
    """這一年有沒有缺頭或缺尾；以資料裡的交易日判斷，資料外的部分看日期。"""
    known = [day for day in calendar if day.year == year]
    late = own[0] > known[0] or (own[0].month, own[0].day) > (1, _YEAR_STARTS_BY)
    early = own[-1] < known[-1] or (calendar[-1].year == year and (own[-1].month, own[-1].day) < (12, _YEAR_ENDS_BY))
    return late or early


def _yearly(days: list[date], equity: np.ndarray, market: np.ndarray | None, trades: np.ndarray, first: int, capital: float, panel: Panel) -> list[dict]:
    rows = metrics.periods(days, equity, capital, monthly=False)
    base = metrics.periods(days, market, capital, monthly=False) if market is not None else [None] * len(rows)
    sold = [days[row - first].year for row in trades["exit_row"] if row >= 0]
    out = []
    for row, other in zip(rows, base, strict=True):
        year = int(row["period"])
        reference = other["net_return"] if other else None
        out.append(
            {
                "year": year,
                "partial": _partial(year, [d for d in days if d.year == year], panel.days),
                "net_profit_twd": row["net_profit_twd"],
                "net_return": row["net_return"],
                "benchmark_return": reference,
                "excess_return": None if reference is None else row["net_return"] - reference,
                "max_drawdown": row["max_drawdown"],
                "closed_trades": sold.count(year),
            }
        )
    return out


def _monthly(days: list[date], equity: np.ndarray, market: np.ndarray | None, capital: float) -> list[dict]:
    rows = metrics.periods(days, equity, capital, monthly=True)
    base = metrics.periods(days, market, capital, monthly=True) if market is not None else [None] * len(rows)
    out = []
    for row, other in zip(rows, base, strict=True):
        year, month = map(int, row["period"].split("-"))
        out.append({"year": year, "month": month, "net_return": row["net_return"], "benchmark_return": other["net_return"] if other else None})
    return out


def _symbols(trades: np.ndarray, columns: np.ndarray, panel: Panel, categories: list[str]) -> list[dict]:
    rows = []
    for col in np.unique(trades["col"]):
        own = trades[trades["col"] == col]
        closed = own[own["reason"] != NONE]
        rows.append(
            {
                "symbol": panel.symbols[columns[col]],
                "name": panel.names[columns[col]],
                "category": categories[col],
                "closed_trades": int(closed.size),
                "open": bool(own.size > closed.size),
                "net_profit_twd": float(own["profit"].sum()),
                "win_rate": _optional((closed["profit"] > 0).mean() if closed.size else 0.0, bool(closed.size)),
            }
        )
    return sorted(rows, key=lambda row: (-row["net_profit_twd"], row["symbol"]))


def _anomalies(panel: Panel, trades: np.ndarray, columns: np.ndarray, first: int, last: int) -> list[dict]:
    """期間內、用得到的標的的未解釋跳動；跳動時有持有的排前面。"""
    at = {day: i for i, day in enumerate(panel.days)}
    column = {panel.symbols[c]: i for i, c in enumerate(columns)}
    rows = []
    for jump in panel.jumps.to_dicts():
        row, col = at[jump["date"]], column.get(jump["symbol"])
        if col is None or not first < row <= last:
            continue
        own = trades[trades["col"] == col]
        held = bool(((own["entry_row"] < row) & ((own["exit_row"] >= row) | (own["exit_row"] < 0))).any())
        rows.append(
            {
                "symbol": jump["symbol"],
                "date": jump["date"].isoformat(),
                "prev_date": jump["prev_date"].isoformat(),
                "prev_close": jump["prev_close"],
                "close": jump["close"],
                "adjusted_return": jump["return"],
                "reason": jump["reason"],
                "held": held,
            }
        )
    return sorted(rows, key=lambda row: (not row["held"], row["date"], row["symbol"]))


def applied_costs(entries: list[dict], used: set[str], days: list[date], spec: Mapping[str, Any]) -> list[dict]:
    first, last = days[0].isoformat(), days[-1].isoformat()
    return [
        {
            "category": entry["category"],
            "effective_from": entry["effective_from"],
            "effective_to": entry["effective_to"],
            "commission_rate": entry["commission_rate"] * spec["cost"]["commission_discount"],
            "sell_tax_rate": float(entry["sell_tax_rate"]),
            "slippage_bps": spec["execution"]["slippage_bps"],
            "min_commission_twd": spec["cost"]["min_commission_twd"],
            "status": entry["status"],
        }
        for entry in entries
        if entry["category"] in used and entry["effective_from"] <= last and (entry["effective_to"] or last) >= first
    ]


def _trade_columns(trades: np.ndarray, columns: np.ndarray, panel: Panel, last: int) -> dict[str, list]:
    """欄式交易明細；欄名同 `backtest_trades` 契約。"""
    iso = [day.isoformat() for day in panel.days]
    closed = trades["reason"] != NONE

    def sold(name: str | np.ndarray) -> list:
        values = trades[name] if isinstance(name, str) else name
        return [float(v) if done else None for v, done in zip(values, closed, strict=True)]

    ended = np.where(closed, trades["exit_row"], last)
    return {
        "id": list(range(1, trades.size + 1)),
        "symbol": [panel.symbols[columns[c]] for c in trades["col"]],
        "name": [panel.names[columns[c]] for c in trades["col"]],
        "status": ["closed" if done else "open" for done in closed],
        "signal_date": [iso[r] for r in trades["signal_row"]],
        "entry_date": [iso[r] for r in trades["entry_row"]],
        "entry_price": trades["entry_price"].tolist(),
        "entry_shares": trades["entry_shares"].tolist(),
        "entry_amount": trades["entry_amount"].tolist(),
        "entry_cost": trades["entry_cost"].tolist(),
        "exit_date": [iso[r] if done else None for r, done in zip(trades["exit_row"], closed, strict=True)],
        "exit_price": sold("exit_price"),
        "exit_shares": sold("exit_shares"),
        "exit_amount": sold("exit_amount"),
        "exit_cost": sold(trades["exit_commission"] + trades["exit_tax"]),
        "exit_reason": [REASONS[r] if done else None for r, done in zip(trades["reason"], closed, strict=True)],
        "last_price": trades["last_price"].tolist(),
        "holding_days": (ended - trades["entry_row"]).tolist(),
        "net_profit_twd": trades["profit"].tolist(),
        "net_return": (trades["profit"] / (trades["entry_amount"] + trades["entry_cost"])).tolist(),
    }


# ---------------------------------------------------------------- 組合


def build(evaluator: Evaluator, spec: Mapping[str, Any], prepared: Prepared, outcome: sim.Outcome, contracts_dir: Path) -> Report:
    panel, universe = evaluator.panel, prepared.universe
    first, last, capital = prepared.first, prepared.last, spec["capital_twd"]
    days = panel.days[first : last + 1]
    ordinals = np.array([day.toordinal() for day in days])
    trades, equity, columns = outcome.trades, outcome.equity, universe.columns
    override = spec["cost"].get("category_override")
    categories = [override or panel.categories[c] for c in columns]

    raw = benchmark_equity(panel, first, last, capital)
    market = filled(raw) if raw is not None else None
    single = spec["universe"]["block"] == "symbols" and len(spec["universe"]["params"]["symbols"]) == 1
    held = buy_and_hold(prepared) if single else None

    net = metrics.curve_metrics(equity, ordinals, capital)
    base = metrics.curve_metrics(market, ordinals, capital) if market is not None else None
    closed = trades[trades["reason"] != NONE]
    commission = float(trades["entry_cost"].sum() + closed["exit_commission"].sum())
    tax = float(closed["exit_tax"].sum())
    slippage = float(trades["entry_slippage"].sum() + closed["exit_slippage"].sum())
    traded = float(trades["entry_amount"].sum() + closed["exit_amount"].sum())
    years = max(int(ordinals[-1] - ordinals[0]), 1) / metrics.DAYS_PER_YEAR
    peak = np.maximum(np.maximum.accumulate(equity), capital)

    member = universe.member[first : last + 1] != 0
    priced = universe.market.priced[first : last + 1]
    used = {categories[c] for c in np.unique(trades["col"])} or set(categories)
    costs = applied_costs(evaluator.cost_entries, used, days, spec)
    catalog = load_catalog(contracts_dir)
    orders = metrics.order_stats(trades, outcome.unfilled)
    result = {
        "schema_version": 2,
        "data_version": panel.data_version,
        "spec_hash": spec_hash(dict(spec)),
        "universe": {
            "label": universe_label(spec["universe"], catalog),
            "symbols": int((member & priced).any(axis=0).sum()),
            "traded": int(np.unique(trades["col"]).size),
        },
        "period": {"start": days[0].isoformat(), "end": days[-1].isoformat(), "bars": len(days)},
        "conventions": {
            "execution": spec["execution"]["price"],
            "returns": "backward_adjusted_total_return" if panel.event_span else "unadjusted_price_return",
            "benchmark": "unavailable" if market is None else "taiex_total_return",
            "direction": "long_only",
            "price_limits": spec["execution"]["price_limits"],
        },
        "costs_applied": costs,
        "capital_twd": capital,
        "metrics": {
            "net": {
                **net,
                "net_profit_twd": float(equity[-1] - capital),
                "exposure": min(1.0, max(0.0, float((outcome.holding / equity).mean()))),
                "max_position_weight": min(1.0, float((outcome.largest / equity).max())),
                "turnover_annual": traded / 2 / float(equity.mean()) / years,
                "total_cost_twd": commission + tax + slippage,
                "commission_twd": commission,
                "tax_twd": tax,
                "slippage_twd": slippage,
            },
            "benchmark": base,
            "buy_and_hold": metrics.curve_metrics(held, ordinals, capital) if held is not None else None,
            "excess_annual_return": net["annual_return"] - base["annual_return"] if base else None,
        },
        "orders": orders,
        "curve": {
            "date": [day.isoformat() for day in days],
            "equity": equity.tolist(),
            "benchmark": [None] * len(days) if raw is None else [None if np.isnan(v) else float(v) for v in raw],
            "buy_and_hold": held.tolist() if held is not None else None,
            "drawdown": np.minimum(equity / peak - 1.0, 0.0).tolist(),
        },
        "yearly": _yearly(days, equity, market, trades, first, capital, panel),
        "monthly": _monthly(days, equity, market, capital),
        "symbols": _symbols(trades, columns, panel, categories),
        "exit_reasons": [
            {"reason": name, "count": int(own.size), "net_profit_twd": float(own["profit"].sum())}
            for code, name in enumerate(REASONS)
            if (own := closed[closed["reason"] == code]).size
        ],
        "anomalies": _anomalies(panel, trades, columns, first, last),
        "limitations": limitations(panel, spec, catalog, days, trades, columns, costs, member=member, first=first, benchmark=raw, limits=prepared.limits),
    }
    summary = {
        "net_profit_twd": result["metrics"]["net"]["net_profit_twd"],
        **{name: net[name] for name in ("total_return", "annual_return", "sharpe", "max_drawdown")},
        "closed_trades": orders["closed_trades"],
        "trials": None,
    }
    return Report(result, _trade_columns(trades, columns, panel, last), summary)
