"""模板定義的共用部分：參數 Schema（取自 contracts/strategy_spec_v1.schema.json）、參數檢查、持倉狀態機。"""

from __future__ import annotations

import json
import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from kstock import indicators

_COMPARE = {"<": operator.lt}


class ParamError(ValueError):
    """模板參數不合法；`field` 是出錯的參數名。"""

    def __init__(self, field_name: str, reason: str) -> None:
        super().__init__(f"{field_name}: {reason}")
        self.field = field_name
        self.reason = reason


def latch(entries: list[bool], exits: list[bool]) -> list[int]:
    """有狀態訊號：空手時看進場條件、持有時看出場條件，每根最多轉換一次。"""
    holding, out = False, []
    for enter, leave in zip(entries, exits, strict=True):
        holding = not leave if holding else enter
        out.append(int(holding))
    return out


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    # (復權收盤價, 參數, contracts 目錄) → 每根收盤後的 0／1 訊號
    signals: Callable[[pl.Series, Mapping, Path], list[int]]
    constraints: tuple[tuple[str, str, str], ...] = ()
    # 參數名 → (指標代號, 指標參數名)：上下限不得寬於指標目錄
    indicator_params: Mapping[str, tuple[str, str]] = field(default_factory=dict)

    def definition(self, contracts_dir: Path) -> dict:
        text = (contracts_dir / "strategy_spec_v1.schema.json").read_text(encoding="utf-8")
        return json.loads(text)["$defs"][self.id]

    def params_schema(self, contracts_dir: Path) -> dict:
        """不含 `$ref` 的參數 Schema；上下限併入指標目錄，跨參數限制放在 `x-constraints`。"""
        text = (contracts_dir / "strategy_spec_v1.schema.json").read_text(encoding="utf-8")
        definitions = json.loads(text)["$defs"]
        schema = definitions[self.id]
        properties = {}
        for name, prop in schema["properties"].items():
            if ref := prop.get("$ref"):
                extra = {key: value for key, value in prop.items() if key != "$ref"}
                prop = {**definitions[ref.rsplit("/", 1)[-1]], **extra}
            properties[name] = self._tighten(name, dict(prop), contracts_dir)
        result = {key: value for key, value in schema.items() if key not in ("title", "description")}
        result["properties"] = properties
        if self.constraints:
            result["x-constraints"] = [list(item) for item in self.constraints]
        return result

    def _tighten(self, name: str, prop: dict, contracts_dir: Path) -> dict:
        if name not in self.indicator_params:
            return prop
        indicator_id, target = self.indicator_params[name]
        catalog = indicators.catalog(contracts_dir)["indicators"]
        params = next(item["params"] for item in catalog if item["id"] == indicator_id)
        limits = next(item for item in params if item["name"] == target)
        prop["minimum"] = max(prop["minimum"], limits["min"])
        prop["maximum"] = min(prop["maximum"], limits["max"])
        return prop

    def check_params(self, params: Mapping, contracts_dir: Path) -> None:
        """型別與契約範圍已由 StrategySpec 模型檢查；這裡檢查指標上限與跨參數大小關係。"""
        for name, prop in self.params_schema(contracts_dir)["properties"].items():
            if name in self.indicator_params and not prop["minimum"] <= params[name] <= prop["maximum"]:
                raise ParamError(name, f"必須介於 {prop['minimum']}～{prop['maximum']}，收到 {params[name]}")
        for left, symbol, right in self.constraints:
            if not _COMPARE[symbol](params[left], params[right]):
                raise ParamError(left, f"必須滿足 {left} {symbol} {right}（{params[left]}、{params[right]}）")
