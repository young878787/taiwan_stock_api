"""StrategySpec 的正規化、雜湊與伺服器端檢查（契約 Schema 表達不了的部分）。"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

from kstock.backtest import templates
from kstock.backtest.costs import load_cost_table
from kstock.userstate import StrategySpec


class SpecError(ValueError):
    """`loc` 是出錯欄位的路徑（例 `("params", "fast")`）。"""

    def __init__(self, loc: tuple[str, ...], reason: str) -> None:
        super().__init__(reason)
        self.loc = loc
        self.reason = reason


def canonical_spec(spec: StrategySpec) -> dict:
    """補齊預設值、參數依型別正規化（12.0 → 12）。"""
    return {**spec.model_dump(mode="json"), "params": spec.typed_params.model_dump(mode="json")}


def spec_hash(spec: StrategySpec) -> str:
    text = json.dumps(canonical_spec(spec), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check_spec(spec: StrategySpec, contracts_dir: Path) -> None:
    if spec.start > spec.end:
        raise SpecError(("end",), "start 不得晚於 end")
    first = load_cost_table(contracts_dir).first_date
    if date.fromisoformat(spec.start) < first:
        raise SpecError(("start",), f"成本表自 {first.isoformat()} 起，start 不得早於該日")
    try:
        templates.check_params(spec.template, canonical_spec(spec)["params"], contracts_dir=contracts_dir)
    except templates.ParamError as exc:
        raise SpecError(("params", exc.field), exc.reason) from None
