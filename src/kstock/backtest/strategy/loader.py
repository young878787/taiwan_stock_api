"""讀 `strategy.py`：執行一次、找出唯一的策略類別，並在讀行情之前先檢查寫法。

這是在本機執行使用者自己的程式，只有 `kbt` 會做；網頁與 API 永遠不載入（ADR 0017）。
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import re
import sys
import types
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kstock.backtest.blocks import library  # noqa: F401  載入就會登錄內建積木
from kstock.backtest.blocks.base import REGISTRY, Param
from kstock.backtest.panel.view import TIMEFRAMES
from kstock.backtest.strategy.base import Strategy
from kstock.backtest.strategy.errors import StrategyProblem, code_problem
from kstock.backtest.strategy.params import Parameter

FILE_NAME = "strategy.py"
METHODS = ("entry", "exit", "rank", "weight")
REENTRY = ("after_reset", "immediate")


@dataclass(frozen=True)
class Setting:
    """一個出場設定：內建出場積木 `block` 的參數 `key`。`name` 和 `block` 相同的是主設定，其餘是附屬參數。"""

    name: str
    block: str
    key: str
    param: Param

    @property
    def main(self) -> bool:
        return self.name == self.block


SETTINGS: dict[str, Setting] = {
    name: Setting(name, block.id, key, block.params[key]) for block in REGISTRY.values() for key, name in block.setting_names.items()
}
_PLAIN = ("timeframe", "reentry", "ordered", *SETTINGS)
_RESERVED = {*_PLAIN, *METHODS, "order"}
_ONE_TRADE = "一檔股票只買進一次、一次全部賣出，不支援分批停利與加碼；想保住獲利用 profit_lock 或 breakeven，想調整大小用 weight 在進場時決定"
_UNSUPPORTED = {  # 寫了不會有作用的名稱，直接說明
    **dict.fromkeys(("add", "scale_in", "scale_out", "adjust_trade_position"), _ONE_TRADE),
    "max_weight": "單檔上限寫在 config.toml 最上層，或用 --max-weight",
}
_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")


@dataclass(frozen=True)
class Definition:
    """一個檢查過的策略類別。"""

    cls: type[Strategy]
    path: Path
    source: bytes
    params: Mapping[str, Parameter]
    uses: Mapping[str, tuple[str, ...]]  # 方法 → 用到的參數
    settings: Mapping[str, Any]  # 出場設定 → 數值或 Parameter；沒有設定的不在裡面

    @property
    def title(self) -> str:
        return self.cls.__name__

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.source).hexdigest()

    @property
    def searchable(self) -> dict[str, Parameter]:
        return {**self.params, **{name: v for name, v in self.settings.items() if isinstance(v, Parameter)}}


def check_setting(name: str, value: object) -> int | float:
    """出場設定的型別與範圍，規則同內建積木。"""
    param = SETTINGS[name].param
    if param.type == "float" and isinstance(value, int | float) and not isinstance(value, bool) and value < 0:
        raise StrategyProblem(f"{name} 要寫正數，例如 {-value:g}；收到 {value:g}")
    return Parameter(param.type, param.default, param.min, param.max, param.step).check(name, value)


def turned_off(name: str) -> None:
    """只有主設定可以寫 `false`。"""
    if not SETTINGS[name].main:
        raise StrategyProblem(f"{name} 不能單獨停用；不要這種出場請寫 {SETTINGS[name].block} = false")


def complete_exits(exits: Mapping[str, Any], off: set[str]) -> dict[str, Any]:
    """補上附屬參數的預設值，順序固定。`off`：明確停用的主設定，它們的附屬參數一起不用。"""
    out = {}
    for name, setting in SETTINGS.items():
        if setting.block in exits:
            out[name] = exits.get(name, setting.param.default)
        elif name in exits and setting.block not in off:
            raise StrategyProblem(f"寫了 {name}，但沒有設定 {setting.block}，不會有作用；請一起設定 {setting.block}")
    return out


def check_order(ordered: list[tuple[str, str]], values: Mapping[str, Any]) -> None:
    for left, right in ordered:
        if not values[left] < values[right]:
            raise StrategyProblem(f"{left}（{values[left]:g}）必須小於 {right}（{values[right]:g}）")


def load(path: Path) -> Definition:
    if not path.is_file():
        raise StrategyProblem(f"找不到策略檔 {path}")
    source = path.read_bytes()
    module = _execute(path, source)
    cls = _only_class(path, module)
    try:
        return _describe(path, source, cls)
    except StrategyProblem as exc:
        raise StrategyProblem(f"{path} 的 {cls.__name__}：{exc}") from None


def _execute(path: Path, source: bytes) -> types.ModuleType:
    module = types.ModuleType(f"kstock_strategy_{hashlib.sha256(source).hexdigest()[:12]}")
    module.__file__ = str(path)
    sys.modules[module.__name__] = module  # dataclass 等標準庫功能會依名稱找回模組
    try:
        exec(compile(source, str(path), "exec"), module.__dict__)
    except ModuleNotFoundError as exc:
        problem = code_problem(path, "載入", exc)
        raise StrategyProblem(f"{problem}；策略要寫在同一個檔案裡，不能匯入旁邊的 .py") from None
    except Exception as exc:
        raise code_problem(path, "載入", exc) from None
    return module


def _only_class(path: Path, module: types.ModuleType) -> type[Strategy]:
    found = [
        value for value in vars(module).values()
        if isinstance(value, type) and issubclass(value, Strategy) and value.__module__ == module.__name__
    ]
    found = list(dict.fromkeys(found))
    if not found:
        raise StrategyProblem(f"{path} 裡沒有策略類別；請寫一個 class 名稱(Strategy)")
    if len(found) > 1:
        raise StrategyProblem(f"{path} 裡有 {len(found)} 個策略類別（{'、'.join(c.__name__ for c in found)}）；一個檔案只能有一個")
    return found[0]


def _describe(path: Path, source: bytes, cls: type[Strategy]) -> Definition:
    # 依寫在類別裡的先後，父類別在前
    members = {name: getattr(cls, name) for base in reversed(cls.__mro__) for name in vars(base) if not name.startswith("_")}
    for name, value in members.items():
        if name in _UNSUPPORTED:
            raise StrategyProblem(f"不能用 {name}：{_UNSUPPORTED[name]}")
        if name not in _RESERVED and not isinstance(value, Parameter):
            _maybe_typo(name)
    if not callable(members.get("entry")):
        raise StrategyProblem("要寫 entry(self, data)，回傳進場條件")
    for name in METHODS[1:]:
        if name in members and not isinstance(members[name], Parameter) and not callable(members[name]):
            raise StrategyProblem(f"{name} 必須是方法")
    if cls.timeframe not in TIMEFRAMES:
        raise StrategyProblem(f"timeframe 必須是 {'、'.join(TIMEFRAMES)} 其中之一，收到 {cls.timeframe!r}")
    if cls.reentry not in REENTRY:
        raise StrategyProblem(f"reentry 必須是 {'、'.join(REENTRY)} 其中之一，收到 {cls.reentry!r}")

    params = {name: value for name, value in members.items() if isinstance(value, Parameter) and name not in SETTINGS}
    for name in params:
        if name in _RESERVED:
            raise StrategyProblem(f"參數不能叫 {name}，這個名稱另有用途")
        if not _NAME.fullmatch(name):
            raise StrategyProblem(f"參數名稱 {name} 只能用小寫英文、數字與底線，且以英文開頭")
    for name in SETTINGS:
        if members[name] is False:
            turned_off(name)
    settings = {name: members[name] for name in SETTINGS if members[name] is not None and members[name] is not False}
    for name, value in settings.items():
        for each in value.candidates() if isinstance(value, Parameter) else [value]:
            check_setting(name, each)
    _check_pairs(cls.ordered, params)

    methods = [name for name in METHODS if name in members]
    uses = _uses(cls, source, methods, params)
    return Definition(cls, path, source, params, uses, settings)


def _maybe_typo(name: str) -> None:
    """`stoploss`、`exits` 這類寫錯的名稱不會報錯，只會默默沒有作用，所以先擋下來。"""
    if close := difflib.get_close_matches(name, [*_PLAIN, *METHODS], n=1, cutoff=0.8):
        raise StrategyProblem(f"沒有 {name} 這個設定，是不是 {close[0]}？")


def _check_pairs(ordered: object, params: Mapping[str, Parameter]) -> None:
    if not isinstance(ordered, list | tuple) or not all(isinstance(p, list | tuple) and len(p) == 2 for p in ordered):
        raise StrategyProblem('ordered 要寫成 [("fast", "slow")] 這樣的清單')
    for name in (name for pair in ordered for name in pair):
        if name not in params:
            raise StrategyProblem(f"ordered 提到沒有定義的參數 {name}")
        if params[name].type == "choice":
            raise StrategyProblem(f"ordered 只能比較數字參數，{name} 是選項")


# ---------------------------------------------------------------- 哪個方法用到哪些參數


def _uses(cls: type[Strategy], source: bytes, methods: list[str], params: Mapping[str, Parameter]) -> dict[str, tuple[str, ...]]:
    """看程式碼裡的 `self.<名稱>`，包含透過其他方法間接用到的。

    `self` 被整個傳出去時無法判斷，就當作全部都用到。漏掉的會在計算時被 `Parameter.__get__` 擋下。
    """
    tree = ast.parse(source)
    bodies: dict[str, ast.FunctionDef] = {}
    classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    for base in reversed(cls.__mro__):
        if base.__module__ == cls.__module__ and base.__name__ in classes:
            bodies |= {node.name: node for node in classes[base.__name__].body if isinstance(node, ast.FunctionDef)}

    def reach(name: str, seen: set[str]) -> set[str]:
        node = bodies.get(name)
        if node is None or name in seen:
            return set()
        seen.add(name)
        owner = next((a.arg for a in (*node.args.posonlyargs, *node.args.args)), None)
        direct = [n for n in ast.walk(node) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == owner]
        whole = sum(isinstance(n, ast.Name) and n.id == owner for n in ast.walk(node)) > len(direct)
        found = set(params) if whole else {n.attr for n in direct if n.attr in params}
        return found.union(*(reach(n.attr, seen) for n in direct))

    return {method: tuple(sorted(reach(method, set()), key=list(params).index)) for method in methods}
