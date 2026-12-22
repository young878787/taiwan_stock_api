"""成本表查表（contracts/cost_schedule.json）。依**成交日**查：第 i 根記帳的成本是第 i−1 根收盤成交的。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path


class CostError(ValueError):
    """成本表沒有涵蓋的類別或日期。"""


@dataclass(frozen=True)
class CostTable:
    entries: tuple[dict, ...]

    @property
    def first_date(self) -> date:
        return date.fromisoformat(min(e["effective_from"] for e in self.entries))

    def entry(self, category: str, day: date) -> dict:
        iso = day.isoformat()
        for item in self.entries:
            if (
                item["category"] == category
                and item["effective_from"] <= iso
                and (item["effective_to"] is None or iso <= item["effective_to"])
            ):
                return item
        raise CostError(f"成本表沒有 {category} 在 {iso} 的區段（涵蓋 {self.first_date.isoformat()} 起）")

    def bar_rates(self, category: str, dates: Sequence[date]) -> tuple[list[float], list[float]]:
        """`run_backtest` 的逐根 (手續費率, 證交稅率)；第 0 根不計成本，沿用第 0 根日期。"""
        executed = [dates[0], *dates[:-1]]
        rows = [self.entry(category, day) for day in executed]
        return [float(r["commission_rate"]) for r in rows], [float(r["sell_tax_rate"]) for r in rows]

    def applied(self, category: str, dates: Sequence[date], *, slippage_bps: float) -> list[dict]:
        """可能成交的日期（最後一根除外）落在哪些區段；欄位依 backtest_result 契約。"""
        used: dict[str, dict] = {}
        for day in dates[:-1] or dates[:1]:
            item = self.entry(category, day)
            used.setdefault(item["effective_from"], item)
        return [
            {
                "effective_from": item["effective_from"],
                "effective_to": item["effective_to"],
                "commission_rate": float(item["commission_rate"]),
                "sell_tax_rate": float(item["sell_tax_rate"]),
                "slippage_bps": float(slippage_bps),
                "status": item["status"],
            }
            for _, item in sorted(used.items())
        ]


def load_cost_table(contracts_dir: Path) -> CostTable:
    document = json.loads((contracts_dir / "cost_schedule.json").read_text(encoding="utf-8"))
    return CostTable(tuple(document["entries"]))
