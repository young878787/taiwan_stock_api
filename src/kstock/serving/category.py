"""證券成本類別與升降單位表的判定（規則與產業名單見 contracts/cost_schedule.json classification）。

服務層 meta 與回測（WP-H）共用；判定不出的一律視為股票（高估成本、保守）。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from kstock.config.settings import settings

# 受益證券（REITs）成本類別仍歸股票（稅率待查證），但升降單位與 ETF 同為二級制
_BENEFICIARY_INDUSTRY = "受益證券"


@lru_cache
def _industries(contracts_dir: Path) -> tuple[frozenset[str], frozenset[str]]:
    doc = json.loads((contracts_dir / "cost_schedule.json").read_text(encoding="utf-8"))
    rules = doc["classification"]
    return frozenset(rules["etf_industries"]), frozenset(rules["etn_industries"])


def classify(symbol: str, industry: str | None) -> str:
    """回傳 `stock`／`etf`／`etn`／`bond_etf`。尾碼 B 只在 ETF 內代表債券（特別股也以 B 結尾）。"""
    etf, etn = _industries(settings.contracts_dir)
    if industry in etf:
        return "bond_etf" if symbol.endswith("B") else "etf"
    return "etn" if industry in etn else "stock"


def tick_rule(symbol: str, industry: str | None) -> str:
    """升降單位表：`stock`（六級制）或 `etf`（ETF／ETN／受益證券的二級制）。"""
    if industry == _BENEFICIARY_INDUSTRY or classify(symbol, industry) != "stock":
        return "etf"
    return "stock"
