"""依指標目錄（contracts/indicators.json）檢查版面裡的指標 id 與參數。

只讀目錄檔，不 import kstock.indicators（同層模組不互相依賴）。
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from typing import Any

from kstock.config.settings import PROJECT_ROOT

CATALOG_PATH = PROJECT_ROOT / "contracts" / "indicators.json"


@lru_cache(maxsize=1)
def _catalog() -> dict[str, dict]:
    document = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return {item["id"]: item for item in document["indicators"]}


def _check_value(spec: dict, value: Any) -> None:
    name = spec["name"]
    if spec["type"] == "enum":
        if value not in spec["values"]:
            raise ValueError(f"參數 {name} 須為 {spec['values']} 之一")
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"參數 {name} 須為數字")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"參數 {name} 不接受 NaN／Infinity")
    if spec["type"] == "integer" and isinstance(value, float) and not value.is_integer():
        raise ValueError(f"參數 {name} 須為整數")
    if not spec["min"] <= value <= spec["max"]:
        raise ValueError(f"參數 {name} 超出範圍 {spec['min']}～{spec['max']}")


def check_indicator(indicator_id: str, params: dict[str, Any]) -> None:
    """不合目錄即拋 ValueError。參數可只給一部分，未給者以目錄預設值檢查 constraints。"""
    indicator = _catalog().get(indicator_id)
    if indicator is None:
        raise ValueError(f"指標目錄沒有 {indicator_id!r}")
    declared = {spec["name"]: spec for spec in indicator["params"]}
    unknown = sorted(set(params) - set(declared))
    if unknown:
        raise ValueError(f"指標 {indicator_id} 沒有參數 {unknown}")
    for name, value in params.items():
        _check_value(declared[name], value)
    merged = {name: spec["default"] for name, spec in declared.items()} | params
    for constraint in indicator.get("constraints", []):
        left, operator, right = constraint.split()
        if operator != "<":
            raise ValueError(f"指標目錄的 constraint 寫法不支援：{constraint}")
        if not merged[left] < merged[right]:
            raise ValueError(f"指標 {indicator_id} 須符合 {constraint}")
