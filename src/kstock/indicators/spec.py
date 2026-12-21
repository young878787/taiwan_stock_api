"""指標目錄（contracts/indicators.json）的讀取、參數驗證與暖機根數。

目錄裡的 `warmup`／`constraints` 是字串運算式；只用 ast 解析白名單節點
（整數常數、參數名、加減、單一大小比較），不執行任何字串。
"""

from __future__ import annotations

import ast
import json
import math
import operator
from collections.abc import Mapping
from pathlib import Path

from kstock.config.settings import settings
from kstock.indicators.errors import IndicatorParamError

_ARITHMETIC = {ast.Add: operator.add, ast.Sub: operator.sub}
_COMPARISON = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}


def catalog(contracts_dir: Path | None = None) -> dict:
    """回傳指標目錄全文（每次都是新物件）；預設讀 `<專案根>/contracts`。"""
    directory = settings.project_root / "contracts" if contracts_dir is None else Path(contracts_dir)
    return json.loads((directory / "indicators.json").read_text(encoding="utf-8"))


def indicator_spec(indicator_id: str, contracts_dir: Path | None = None) -> dict:
    """目錄中單一指標的定義。"""
    for spec in catalog(contracts_dir)["indicators"]:
        if spec["id"] == indicator_id:
            return spec
    raise IndicatorParamError("id", f"未知指標 {indicator_id!r}")


def validate_params(
    indicator_id: str, params: Mapping | None = None, *, contracts_dir: Path | None = None
) -> dict:
    """驗證參數並補上預設值，回傳完整參數（`number` 型一律轉成 float）。"""
    return resolve_params(indicator_spec(indicator_id, contracts_dir), params)


def warmup_by_output(
    indicator_id: str, params: Mapping | None = None, *, contracts_dir: Path | None = None
) -> dict[str, int]:
    """各輸出欄第一個非 null 值的索引（0 起算）。"""
    spec = indicator_spec(indicator_id, contracts_dir)
    values = resolve_params(spec, params)
    result = {}
    for output, expression in spec["warmup"].items():
        index = _evaluate(_parse(expression), values, expression)
        if type(index) is not int:
            raise ValueError(f"目錄運算式結果不是整數：{expression!r}")
        result[output] = index
    return result


def warmup(indicator_id: str, params: Mapping | None = None, *, contracts_dir: Path | None = None) -> int:
    """全部輸出欄都有值的第一個索引（各欄暖機根數的最大值）。"""
    return max(warmup_by_output(indicator_id, params, contracts_dir=contracts_dir).values())


def resolve_params(spec: dict, params: Mapping | None) -> dict:
    """依單一指標定義驗證參數；供已持有定義的呼叫端使用。"""
    if params is None:
        params = {}
    if not isinstance(params, Mapping):
        raise IndicatorParamError("params", f"必須是物件，收到 {type(params).__name__}")
    known = {p["name"] for p in spec["params"]}
    for name in params:
        if name not in known:
            raise IndicatorParamError(str(name), f"指標 {spec['id']} 沒有這個參數")
    values = {p["name"]: _coerce(p, params.get(p["name"], p["default"])) for p in spec["params"]}
    for constraint in spec.get("constraints", []):
        _check_constraint(constraint, values)
    return values


def _coerce(param: dict, value):
    """型別嚴格：bool 不算整數或數值；整數參數不接受 5.0。"""
    name, kind = param["name"], param["type"]
    if kind == "enum":
        if not isinstance(value, str) or value not in param["values"]:
            raise IndicatorParamError(name, f"必須是 {param['values']} 之一，收到 {value!r}")
        return value
    if kind == "integer":
        expected, label = int, "整數"
    elif kind == "number":
        expected, label = (int, float), "數值"
    else:
        raise ValueError(f"目錄參數型別未支援：{kind!r}")
    if isinstance(value, bool) or not isinstance(value, expected):
        raise IndicatorParamError(name, f"必須是{label}，收到 {value!r}")
    # NaN 與任何界限比較都為 False，須另外擋
    if (isinstance(value, float) and math.isnan(value)) or not param["min"] <= value <= param["max"]:
        raise IndicatorParamError(name, f"必須介於 {param['min']}～{param['max']}，收到 {value!r}")
    return float(value) if kind == "number" else int(value)


def _parse(expression: str) -> ast.expr:
    try:
        return ast.parse(expression, mode="eval").body
    except SyntaxError as exc:
        raise ValueError(f"目錄運算式無法解析：{expression!r}") from exc


def _evaluate(node: ast.expr, values: Mapping, expression: str) -> int | float:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.Name) and type(values.get(node.id)) in (int, float):
        return values[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _ARITHMETIC:
        left = _evaluate(node.left, values, expression)
        return _ARITHMETIC[type(node.op)](left, _evaluate(node.right, values, expression))
    raise ValueError(f"目錄運算式含不支援的內容：{expression!r}")


def _check_constraint(expression: str, values: Mapping) -> None:
    node = _parse(expression)
    if not (isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _COMPARISON):
        raise ValueError(f"目錄運算式不是單一大小比較：{expression!r}")
    left = _evaluate(node.left, values, expression)
    right = _evaluate(node.comparators[0], values, expression)
    if not _COMPARISON[type(node.ops[0])](left, right):
        names = [n.id for n in ast.walk(node) if isinstance(n, ast.Name)]
        given = "、".join(f"{n}={values[n]}" for n in names)
        raise IndicatorParamError(names[0] if names else "params", f"違反限制 {expression}（{given}）")
