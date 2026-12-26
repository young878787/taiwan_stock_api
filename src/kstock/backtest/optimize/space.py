"""搜尋空間：檢查請求、列舉參數組合。不載入編譯核心，API 服務直接使用。"""

from __future__ import annotations

import copy
import itertools
import math
import random
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from kstock.backtest.blocks.check import SpecError, load_catalog, param_value, resolve, spec_hash
from kstock.userstate.backtests.catalog import BlockParam, StrategyCatalog
from kstock.userstate.backtests.spec import OptimizeSpec, PortfolioSpec, SearchAxis, StrategySpec

_PLACES = {"universe": "宇宙", "entry": "進場", "ranking": "排名", "weight": "權重", "filters": "過濾", "exits": "出場"}
_PORTFOLIO = {"max_positions": ("最多同時持有", "檔"), "reentry": ("停損停利後再進場", None)}


@dataclass(frozen=True)
class Axis:
    path: str
    title: str
    unit: str | None
    values: list


def add_years(day: date, years: int) -> date:
    """2 月 29 日遇到平年時取 2 月 28 日。"""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def _call(base: Mapping[str, Any], path: str) -> tuple[Mapping[str, Any] | None, str, str]:
    """path → （積木設定, 積木種類, 參數名稱）；沒有這個積木時第一項為 None。"""
    place, *rest = path.split(".")
    if place in ("filters", "exits"):
        index, name = int(rest[0]), rest[1]
        calls = base[place]
        return (calls[index] if index < len(calls) else None), place, name
    return base.get(place), place, rest[0]


def _param(base: Mapping[str, Any], path: str, catalog: StrategyCatalog) -> tuple[BlockParam, str]:
    """path 指到的參數定義，以及「進場『EMA 交叉』：快線根數」這樣的說明。"""
    call, place, name = _call(base, path)
    if call is None:
        raise SpecError((), f"策略沒有設定{_PLACES[place]}條件，不能搜尋 {path}")
    kind = place.rstrip("s")
    block = next(item for item in catalog.blocks if item.id == call["block"] and item.kind == kind)
    param = next((item for item in block.params if item.name == name), None)
    if param is None:
        raise SpecError((), f"{block.title}沒有這個參數：{name}")
    if param.type == "symbols":
        raise SpecError((), "代碼不能當成搜尋的參數")
    return param, f"{_PLACES[place]}「{block.title}」：{param.title}"


def _kind(base: Mapping[str, Any], path: str, catalog: StrategyCatalog) -> str:
    """path 指到的值是哪一種：int／float／choice。"""
    if not path.startswith("portfolio."):
        return _param(base, path, catalog)[0].type
    name = path.split(".")[1]
    if name not in _PORTFOLIO:
        raise SpecError((), f"不能搜尋這個設定：{path}")
    return "int" if name == "max_positions" else "choice"


def _checked(base: Mapping[str, Any], path: str, value: object, catalog: StrategyCatalog, loc: tuple) -> object:
    if not path.startswith("portfolio."):
        return param_value(value, _param(base, path, catalog)[0], loc)
    name = path.split(".")[1]
    try:
        return getattr(PortfolioSpec.model_validate({name: value}), name)
    except ValidationError:
        raise SpecError(loc, f"{_PORTFOLIO[name][0]}的值不正確：{value}") from None


def axes(document: Mapping[str, Any], contracts_dir: Path) -> list[Axis]:
    """`document` 是 `resolve_optimization` 的結果。"""
    catalog, out = load_catalog(contracts_dir), []
    for item in document["space"]:
        path = item["path"]
        if path.startswith("portfolio."):
            title, unit = _PORTFOLIO[path.split(".")[1]]
        else:
            param, title = _param(document["base"], path, catalog)
            unit = param.unit
        out.append(Axis(path, title, unit, item["values"]))
    return out


def _axis(base: Mapping[str, Any], index: int, item: SearchAxis, catalog: StrategyCatalog) -> dict[str, Any]:
    kind = _located(base, item.path, catalog, ("space", index, "path"))
    for i, path in enumerate(item.also):
        loc = ("space", index, "also", i)
        if (other := _located(base, path, catalog, loc)) != kind:
            raise SpecError(loc, f"{path} 的型別（{other}）和 {item.path}（{kind}）不同，不能共用同一個值")
    checked = [
        [_checked(base, path, value, catalog, ("space", index, "values", i)) for path in (item.path, *item.also)][0]
        for i, value in enumerate(item.values)
    ]
    unique = list(dict.fromkeys(checked))
    # 數值由小到大，相鄰的位置才代表相鄰的參數
    values = unique if any(isinstance(v, str) for v in unique) else sorted(unique)
    return {"path": item.path, "values": values, **({"also": item.also} if item.also else {})}


def _located(base: Mapping[str, Any], path: str, catalog: StrategyCatalog, loc: tuple) -> str:
    try:
        return _kind(base, path, catalog)
    except SpecError as exc:
        raise SpecError(loc, exc.reason) from None


def _ordered(base: Mapping[str, Any], pairs: list[list[str]], catalog: StrategyCatalog) -> list[list[str]]:
    for i, pair in enumerate(pairs):
        for j, path in enumerate(pair):
            if _located(base, path, catalog, ("ordered", i, j)) == "choice":
                raise SpecError(("ordered", i, j), f"只能比較數字的大小，{path} 是選項")
    return pairs


def total(document: Mapping[str, Any]) -> int:
    return math.prod(len(item["values"]) for item in document["space"])


def combine(document: Mapping[str, Any], point: tuple[int, ...]) -> dict[str, Any]:
    """把一組參數填進策略，共用的位置（`also`）一併改寫；尚未檢查。"""
    spec = copy.deepcopy(dict(document["base"]))
    for item, i in zip(document["space"], point, strict=True):
        for path in (item["path"], *item.get("also", ())):
            call, _, name = _call(spec, path)
            target = call if path.startswith("portfolio.") else call["params"]
            target[name] = item["values"][i]
    return spec


def _value(spec: Mapping[str, Any], path: str) -> Any:
    call, _, name = _call(spec, path)
    return (call if path.startswith("portfolio.") else call["params"])[name]


def points(document: Mapping[str, Any]) -> Iterator[tuple[int, ...]]:
    """要試的組合，以各軸候選值的位置表示。隨機搜尋依種子不重複抽樣，組合不多時全跑。"""
    sizes = [len(item["values"]) for item in document["space"]]
    count = math.prod(sizes)
    if document["method"] == "grid" or count <= document["max_trials"]:
        yield from itertools.product(*map(range, sizes))
        return
    for number in sorted(random.Random(document["seed"]).sample(range(count), document["max_trials"])):
        place = []
        for size in reversed(sizes):
            number, digit = divmod(number, size)
            place.append(digit)
        yield tuple(reversed(place))


def params_at(document: Mapping[str, Any], point: tuple[int, ...]) -> dict[str, Any]:
    return {item["path"]: item["values"][i] for item, i in zip(document["space"], point, strict=True)}


def candidate(document: Mapping[str, Any], point: tuple[int, ...], contracts_dir: Path) -> dict[str, Any] | None:
    """一組參數的完整策略；參數互相矛盾（例：快線不小於慢線）時為 None。"""
    spec = combine(document, point)
    if any(not _value(spec, low) < _value(spec, high) for low, high in document.get("ordered", ())):
        return None
    try:
        return resolve(StrategySpec.model_validate(spec), contracts_dir)
    except SpecError:
        return None


def resolve_optimization(spec: OptimizeSpec, contracts_dir: Path) -> dict[str, Any]:
    """檢查並補齊預設值；回傳的內容足以重跑，格式仍符合 optimize_spec 契約。"""
    try:
        base = resolve(spec.base, contracts_dir)
    except SpecError as exc:
        raise SpecError(("base", *exc.loc), exc.reason) from None
    catalog = load_catalog(contracts_dir)
    document = {**spec.model_dump(mode="json"), "base": base}
    document["space"] = [_axis(base, i, item, catalog) for i, item in enumerate(spec.space)]
    # 沒有用到就不寫：先前存下來的請求內容與雜湊維持原樣
    if not _ordered(base, document["ordered"], catalog):
        del document["ordered"]

    count = total(document)
    if count < 2:
        raise SpecError(("space",), "至少要有 2 組參數才能比較")
    if spec.method == "grid" and count > spec.max_trials:
        raise SpecError(("space",), f"共有 {count:,} 組，超過上限 {spec.max_trials:,} 組；請減少候選值，或改用隨機搜尋")
    start, end = date.fromisoformat(spec.base.period.start), date.fromisoformat(spec.base.period.end)
    if add_years(start, spec.validation.holdout_years + 1) > end:
        raise SpecError(("validation", "holdout_years"), "扣掉保留期後，用來搜尋的期間不到 1 年；請拉長期間或縮短保留期")
    if spec.method == "grid" and all(candidate(document, point, contracts_dir) is None for point in points(document)):
        raise SpecError(("space",), "每一組參數都互相矛盾（例：快線根數不小於慢線），沒有可以執行的組合")
    return document


def optimization_hash(document: Mapping[str, Any]) -> str:
    """策略名稱不影響結果，不列入雜湊。"""
    return spec_hash({**document, "base": {**document["base"], "name": ""}})
