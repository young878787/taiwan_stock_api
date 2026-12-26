"""積木的登錄機制。

新增一個積木只要在 `library/` 的任一個檔案寫一個函式並加上 `@block(...)`，再跑
`uv run python -m kstock.backtest.blocks` 重產目錄；前端表單、參數檢查、最佳化範圍與截斷測試都由登錄產生。

函式介面 `fn(data, p)`：`data["close"]` 等欄位是「K 棒 × 標的」矩陣（價格已復權，沒有值為 NaN），
`p` 是參數。只能用當根以前的資料（截斷測試會檢查）。各種積木的回傳值：

- 宇宙、進場、過濾：布林矩陣。進場回傳「條件成立中」的狀態，不是觸發的那一天。
- 排名：分數矩陣，愈大愈優先；NaN 不參與排名。
- 權重：倍數矩陣，1＝平均分配的一份；NaN 或 ≤ 0 不買。沒有內建的積木，只由 `kbt` 的策略產生。
- 出場：布林矩陣（函式多收一個進場狀態 `fn(data, p, state)`），或用 `setting` 指定撮合核心的設定。

進場在策略的週期（日、週、月）上計算；其他積木一律用日資料，天數都是交易日。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from kstock.backtest.panel.fields import ATTRIBUTES, FIELDS, latest

KINDS = ("universe", "entry", "filter", "ranking", "weight", "exit")


@dataclass(frozen=True)
class Param:
    title: str
    type: str  # int／float／choice／symbols
    default: Any
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str | None = None
    choices: tuple[tuple[str, str], ...] | None = None
    description: str = ""


def Int(low: int, high: int, default: int, title: str, *, step: int = 1, unit: str | None = None, description: str = "") -> Param:
    return Param(title, "int", default, low, high, step, unit, None, description)


def Float(low: float, high: float, default: float, title: str, *, step: float, unit: str | None = None, description: str = "") -> Param:
    return Param(title, "float", default, low, high, step, unit, None, description)


def Choice(default: str, title: str, choices: Mapping[str, str], *, description: str = "") -> Param:
    return Param(title, "choice", default, choices=tuple(choices.items()), description=description)


def Symbols(low: int, high: int, default: list[str], title: str, *, description: str = "") -> Param:
    return Param(title, "symbols", default, low, high, None, None, None, description)


ORDER = Choice("high", "優先順序", {"high": "由高到低", "low": "由低到高"})


@dataclass(frozen=True)
class Block:
    id: str
    kind: str
    title: str
    description: str
    fields: tuple[str, ...]
    params: Mapping[str, Param]
    ordered: tuple[tuple[str, str], ...]
    compute: Callable | None
    # 橫跨標的比較（例如排名前 N）：不能分批計算
    across: bool = False
    # 出場積木：撮合核心的設定名稱
    setting: str | None = None

    @property
    def setting_names(self) -> dict[str, str]:
        """參數 → 撮合核心與 `kbt` 的設定名稱：第一個參數沿用出場名稱，其餘為「名稱_參數」。"""
        return {} if self.setting is None else {p: self.setting if i == 0 else f"{self.setting}_{p}" for i, p in enumerate(self.params)}

    @property
    def available(self) -> str:
        return latest([FIELDS[name].available for name in self.fields])


REGISTRY: dict[str, Block] = {}


def block(
    *,
    id: str,
    kind: str,
    title: str,
    description: str,
    fields: tuple[str, ...] = (),
    params: Mapping[str, Param] | None = None,
    ordered: tuple[tuple[str, str], ...] = (),
    across: bool = False,
    setting: str | None = None,
) -> Callable[[Callable], Callable]:
    """登錄一個積木。排名積木自動加上 `order`（由高到低／由低到高）。"""
    if kind not in KINDS:
        raise ValueError(f"未知的積木種類：{kind}")
    if id in REGISTRY:
        raise ValueError(f"積木代號重複：{id}")
    if unknown := set(fields) - (set(FIELDS) - set(ATTRIBUTES)):
        raise ValueError(f"{id} 用了沒有登錄的欄位：{sorted(unknown)}")
    given = dict(params or {})
    if kind == "ranking":
        given["order"] = ORDER

    def register(fn: Callable) -> Callable:
        REGISTRY[id] = Block(id, kind, title, description, tuple(fields), given, ordered, None if setting else fn, across, setting)
        return fn

    return register
