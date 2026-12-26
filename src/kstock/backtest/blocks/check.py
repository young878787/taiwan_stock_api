"""策略設定的檢查與正規化。只依積木目錄，不載入編譯核心，API 服務直接使用。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter, ValidationError

from kstock.userstate.backtests.catalog import BlockParam, StrategyBlock, StrategyCatalog
from kstock.userstate.backtests.spec import BlockCall, StrategySpec
from kstock.userstate.contract import Symbol

FILE_NAME = "strategy_blocks.json"
RULES_VERSION = 4  # 撮合、指標或積木的算法改變時加一：同樣的設定才會重算，不會拿到舊結果
BLOCKING_EXITS = {  # 出場後進場條件要先消失過
    "stop_loss", "take_profit", "trailing_stop", "max_hold", "atr_stop", "breakeven", "profit_lock", "atr_trail", "stale_exit", "time_exit",
}
_SYMBOLS = TypeAdapter(list[Symbol])


class SpecError(ValueError):
    """`loc` 是出錯欄位的路徑（例 `("entry", "params", "fast")`）；`reason` 可直接給使用者看。"""

    def __init__(self, loc: tuple[str | int, ...], reason: str) -> None:
        super().__init__(reason)
        self.loc = loc
        self.reason = reason


@lru_cache(maxsize=4)
def load_catalog(contracts_dir: Path) -> StrategyCatalog:
    return StrategyCatalog.model_validate_json((contracts_dir / FILE_NAME).read_text(encoding="utf-8"))


def _number(value: object, param: BlockParam, loc: tuple) -> int | float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SpecError(loc, f"{param.title}必須是數字")
    if param.type == "int":
        if value != int(value):
            raise SpecError(loc, f"{param.title}必須是整數")
        value = int(value)
    else:
        value = float(value)
    if not param.min <= value <= param.max:
        raise SpecError(loc, f"{param.title}必須介於 {param.min:g}～{param.max:g}，收到 {value:g}")
    return value


def param_value(value: object, param: BlockParam, loc: tuple) -> object:
    if param.type in ("int", "float"):
        return _number(value, param, loc)
    if param.type == "choice":
        allowed = [choice.value for choice in param.choices or []]
        if value not in allowed:
            raise SpecError(loc, f"{param.title}必須是 {'、'.join(allowed)} 其中之一")
        return value
    try:
        symbols = _SYMBOLS.validate_python(value, strict=True)
    except ValidationError:
        raise SpecError(loc, "代碼格式不正確") from None
    symbols = sorted(set(symbols))
    if not param.min <= len(symbols) <= param.max:
        raise SpecError(loc, f"代碼要有 {param.min:g}～{param.max:g} 檔")
    return symbols


def _call(call: BlockCall, kind: str, loc: tuple, catalog: StrategyCatalog) -> tuple[StrategyBlock, dict]:
    """檢查一個積木；回傳定義與補齊預設值的參數。"""
    found = next((item for item in catalog.blocks if item.id == call.block and item.kind == kind), None)
    if found is None:
        raise SpecError((*loc, "block"), f"沒有這個積木：{call.block}")
    known = {param.name: param for param in found.params}
    for name in call.params:
        if name not in known:
            raise SpecError((*loc, "params", name), f"{found.title}沒有這個參數：{name}")
    params = {name: param_value(call.params.get(name, param.default), param, (*loc, "params", name)) for name, param in known.items()}
    for left, right in found.ordered:
        if not params[left] < params[right]:
            raise SpecError((*loc, "params", left), f"{known[left].title}必須小於{known[right].title}")
    return found, {"block": call.block, "params": params}


def resolve(spec: StrategySpec, contracts_dir: Path) -> dict:
    """檢查並補齊全部預設值；回傳的內容足以重跑，格式仍符合 strategy_spec 契約。"""
    catalog = load_catalog(contracts_dir)
    if spec.period.start >= spec.period.end:
        raise SpecError(("period", "end"), "結束日必須晚於起始日")
    costs = json.loads((contracts_dir / "cost_schedule.json").read_text(encoding="utf-8"))["entries"]
    first = min(entry["effective_from"] for entry in costs)
    if spec.period.start < first:
        raise SpecError(("period", "start"), f"成本表自 {first} 起，起始日不得早於該日")

    result = spec.model_dump(mode="json")
    used: list[StrategyBlock] = []
    for name in ("universe", "entry", "ranking", "weight"):
        call = getattr(spec, name)
        if call is not None:
            block, result[name] = _call(call, name, (name,), catalog)
            used.append(block)
    for name, kind in (("filters", "filter"), ("exits", "exit")):
        result[name] = []
        for i, call in enumerate(getattr(spec, name)):
            block, resolved = _call(call, kind, (name, i), catalog)
            result[name].append(resolved)
            used.append(block)

    exits = [call["block"] for call in result["exits"]]
    for i, name in enumerate(exits):
        if name in exits[:i]:
            raise SpecError(("exits", i, "block"), "同一種出場條件只能用一次")
    if "rank_out" in exits and spec.ranking is None:
        raise SpecError(("exits", exits.index("rank_out"), "block"), "「跌出排名」要搭配排名積木")
    if spec.portfolio.max_weight is not None and spec.weight is None:
        raise SpecError(("portfolio", "max_weight"), "單檔上限要搭配權重（weight），否則每檔都是平均分配，不會有作用")
    if spec.entry.block == "always" and spec.portfolio.reentry == "after_reset" and BLOCKING_EXITS & set(exits):
        raise SpecError(
            ("portfolio", "reentry"),
            "進場條件「一律成立」永遠不會消失，停損、停利或到期賣出後就不會再買同一檔；請把再進場改成「條件還在就能再買」",
        )
    execution = next(item for item in catalog.executions if item.id == spec.execution.price)
    for block in used:
        if block.available not in execution.accepts:
            late = [f.title for f in catalog.fields if f.id in block.fields and f.available not in execution.accepts]
            raise SpecError(
                ("execution", "price"),
                f"「{block.title}」用到{'、'.join(late)}，盤後定價撮合時還沒公布，不能選{execution.title}；最早是次日開盤",
            )
    return result


def spec_hash(resolved: dict) -> str:
    """同一組設定的雜湊；名稱不影響結果，不列入。"""
    content = {**{key: value for key, value in resolved.items() if key != "name"}, "rules": RULES_VERSION}
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def universe_label(call: Mapping[str, Any], catalog: StrategyCatalog) -> str:
    params = call["params"]
    if call["block"] == "symbols":
        symbols = params["symbols"]
        return "、".join(symbols) if len(symbols) <= 3 else f"{symbols[0]} 等 {len(symbols)} 檔"
    title = next((item.title for item in catalog.blocks if item.id == call["block"]), call["block"])
    return title.replace(" N ", f" {params['n']} ") if "n" in params else title


def label(spec: Mapping[str, Any], contracts_dir: Path) -> str:
    """一行說明：宇宙｜進場與參數｜週期。第一版轉過來、參數沒有補齊的設定也可以用。"""
    catalog = load_catalog(contracts_dir)
    entry = spec["entry"]
    block = next((item for item in catalog.blocks if item.id == entry["block"]), None)
    title = block.title if block else entry["block"]
    # 依目錄的參數順序：設定存進 jsonb 之後，鍵的順序會變
    values = [entry["params"].get(param.name) for param in block.params] if block else []
    numbers = "/".join(f"{value:g}" for value in values if isinstance(value, int | float))
    parts = [universe_label(spec["universe"], catalog), f"{title} {numbers}".strip()]
    if spec["timeframe"] != "1d":
        parts.append({"1w": "週線", "1mo": "月線"}[spec["timeframe"]])
    return "｜".join(parts)
