"""策略類別 → 引擎的積木。引擎、最佳化與報告不必知道策略是 Python 寫的，數字才會與網頁相同。

積木一律「橫跨標的」（`across=True`）：引擎預設每 256 檔分批計算，策略拿全體平均來比較時，
分批會算出不同的訊號，而且沒有任何錯誤訊息。
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import Any

import numpy as np

from kstock.backtest.blocks.base import ORDER, REGISTRY, Block
from kstock.backtest.blocks.evaluate import Data, compute
from kstock.backtest.panel import Panel, PanelError, StalePanel, View
from kstock.backtest.panel.fields import ATTRIBUTES, FIELDS
from kstock.backtest.strategy.errors import StrategyProblem, code_problem, suggest
from kstock.backtest.strategy.loader import SETTINGS, Definition

_KINDS = {"entry": ("entry", "進場"), "exit": ("exit", "出場"), "rank": ("ranking", "排名"), "weight": ("weight", "權重")}
NUMERIC = {"rank": "分數", "weight": "倍數"}  # 回傳數字的方法，其餘回傳布林
_KEEP = 2  # 同時留幾份面板的名單：正式的一份，加上截斷檢查用的一份


class Members:
    """逐日名單：和引擎決定「能不能買」用的是同一個宇宙積木。"""

    def __init__(self, universe: Mapping[str, Any]) -> None:
        self._universe = universe
        self._made: list[tuple[Panel, np.ndarray]] = []
        self._lock = threading.Lock()

    def on(self, panel: Panel) -> np.ndarray:
        with self._lock:
            for known, member in self._made:
                if known is panel:
                    return member
            member = compute(REGISTRY[self._universe["block"]], View(panel), self._universe["params"])
            self._made = [*self._made[-(_KEEP - 1) :], (panel, member)]
            return member


class StrategyData:
    """策略方法拿到的 `data`：`data["close"]` 等欄位、`data.market`、`data.industry`、`data.members` 與 `data.symbols`。都是唯讀。"""

    def __init__(self, data: Data, members: Members, seen: set[str], allowed: frozenset[str] | None) -> None:
        self._data, self._members, self._seen, self._allowed = data, members, seen, allowed

    def __getitem__(self, name: str) -> np.ndarray:
        if name in ATTRIBUTES:
            raise StrategyProblem(f"{name} 要寫成 data.{name}")
        if name not in FIELDS:
            raise StrategyProblem(f"沒有「{name}」這個欄位，{suggest(str(name), FIELDS)}")
        self._record(name)
        return _read_only(self._data[name])

    def _record(self, name: str) -> None:
        if self._allowed is not None and name not in self._allowed:
            raise StrategyProblem(f"讀了檢查時沒有出現的欄位「{name}」；請讓每次計算都讀同樣的欄位，再決定要不要用")
        self._seen.add(name)

    @property
    def shape(self) -> tuple[int, int]:
        """（日期數, 股票數）。"""
        return self._data.shape

    @property
    def symbols(self) -> list[str]:
        """每一欄的代碼。"""
        return self._data.symbols

    @property
    def members(self) -> np.ndarray:
        """當天在名單內為真。和其他股票比較時一定要用它，否則會混入之後才入選的公司。"""
        view = self._data._view  # noqa: SLF001  積木的資料物件沒有公開面板，而引擎不為此修改
        return _read_only(self._bars(self._members.on(view.panel)[:, self._data._own]))  # noqa: SLF001

    @property
    def market(self) -> np.ndarray:
        """大盤（TAIEX 含息報酬指數）的收盤，每一欄相同；週、月線是該週期最後一個交易日的收盤。"""
        self._record("market")
        line = self._bars(self._data._view.panel.benchmark)  # noqa: SLF001
        return np.broadcast_to(line[:, None], self._data.shape)  # 本來就是唯讀

    @property
    def industry(self) -> np.ndarray:
        """每一欄的產業名稱，給 ta.group_mean、ta.group_rank 用。是今天的分類，歷史期間有前視偏差。"""
        self._record("industry")
        names = self._data._view.panel.industries  # noqa: SLF001
        return _read_only(np.array([names[c] for c in self._data._own], dtype=np.str_))  # noqa: SLF001

    def _bars(self, daily: np.ndarray) -> np.ndarray:
        """每日的值 → 本週期的 K 棒（取訊號日那一天）。"""
        view = self._data._view  # noqa: SLF001
        return daily if self._data.shape[0] == len(view.panel.days) else daily[view.signal_rows]


def _read_only(matrix: np.ndarray) -> np.ndarray:
    """引擎的快取是大家共用的，不能被策略改到。"""
    view = matrix.view()
    view.flags.writeable = False
    return view


class Method:
    """策略的一個方法，介面同積木函式。封存前記錄讀了哪些欄位；封存後讀到其他欄位就中止。"""

    def __init__(self, definition: Definition, name: str, members: Members) -> None:
        self.definition, self.name, self.members = definition, name, members
        self.seen: set[str] = set()
        self.allowed: frozenset[str] | None = None

    def __call__(self, data: Data, params: Mapping[str, Any], *_: Any) -> np.ndarray:
        definition = self.definition
        instance = object.__new__(definition.cls)  # 每次都是新的物件，不同組參數之間不會互相影響
        instance.__dict__.update(params)
        given = StrategyData(data, self.members, self.seen, self.allowed)
        try:
            with np.errstate(all="ignore"):
                out = getattr(instance, self.name)(given)
        except (MemoryError, PanelError, StalePanel):
            raise  # 不是策略的錯：由引擎重讀或回報
        except Exception as exc:
            raise code_problem(definition.path, self.name, exc) from None
        return self._checked(out, data.shape)

    def _checked(self, out: object, shape: tuple[int, int]) -> np.ndarray:
        where = f"{self.definition.path}（{self.name}）"
        if not isinstance(out, np.ndarray):
            raise StrategyProblem(f"{where}：要回傳「日期 × 股票」的矩陣，收到 {type(out).__name__}")
        if out.shape != shape:
            raise StrategyProblem(f"{where}：回傳的形狀是 {out.shape}，應該是 {shape}（日期數, 股票數）")
        if self.name not in NUMERIC:
            if out.dtype != np.bool_:
                raise StrategyProblem(f"{where}：要回傳布林矩陣（條件是否成立），收到 {out.dtype}")
            return out
        if out.dtype.kind not in "fiu":
            raise StrategyProblem(f"{where}：要回傳數字矩陣（{NUMERIC[self.name]}），收到 {out.dtype}")
        out = out.astype(np.float64, copy=False)
        return np.where(np.isfinite(out), out, np.nan)  # 除以 0 得到的無限大不能排第一，也不能當倍數


class Converted:
    """一個策略類別轉成的積木；宇宙固定後才能轉，因為名單要跟著宇宙。"""

    def __init__(self, definition: Definition, universe: Mapping[str, Any]) -> None:
        self.definition = definition
        members = Members(universe)
        self.methods = {name: Method(definition, name, members) for name in definition.uses}

    def block_id(self, method: str) -> str:
        """代號含程式內容的雜湊：改了策略，設定的雜湊也跟著變。"""
        return f"local_{method}_{self.definition.sha256[:12]}"

    def block(self, method: str) -> Block:
        definition, (kind, title) = self.definition, _KINDS[method]
        used = definition.uses[method]
        params = {name: definition.params[name].as_block_param(name) for name in used}
        if kind == "ranking":
            params["order"] = ORDER
        fields = tuple(name for name in FIELDS if name in self.methods[method].seen)
        return Block(
            id=self.block_id(method), kind=kind, title=f"{definition.title} 的{title}",
            description=f"{definition.path.name} 的 {method}。", fields=fields, params=params,
            ordered=tuple((a, b) for a, b in definition.cls.ordered if a in used and b in used),
            compute=self.methods[method], across=True,
        )

    def seal(self, fields: Mapping[str, list[str]]) -> None:
        """定案每個方法用到的欄位；之後讀到其他欄位就中止。"""
        for name, method in self.methods.items():
            method.seen = set(fields[name])
            method.allowed = frozenset(fields[name])

    def fields(self) -> dict[str, list[str]]:
        return {name: [f for f in FIELDS if f in method.seen] for name, method in self.methods.items()}

    def register(self) -> None:
        """登錄到積木目錄；用完要 `unregister`。"""
        REGISTRY.update({self.block_id(name): self.block(name) for name in self.methods})

    def unregister(self) -> None:
        for name in self.methods:
            REGISTRY.pop(self.block_id(name), None)

    # ------------------------------------------------------------ 策略設定

    def call(self, method: str, values: Mapping[str, Any]) -> dict[str, Any]:
        return {"block": self.block_id(method), "params": {name: values[name] for name in self.definition.uses[method]}}

    def rules(self, values: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any]:
        """`strategy_spec` 裡屬於買賣規則的部分。"""
        leave = self.call("exit", values) if "exit" in self.methods else {"block": "signal_off", "params": {}}
        built_in: dict[str, dict[str, Any]] = {}
        for name, value in settings.items():
            built_in.setdefault(SETTINGS[name].block, {})[SETTINGS[name].key] = value
        return {
            "timeframe": self.definition.cls.timeframe,
            "entry": self.call("entry", values),
            "ranking": self.call("rank", values) if "rank" in self.methods else None,
            "weight": self.call("weight", values) if "weight" in self.methods else None,
            "exits": [leave, *({"block": block, "params": params} for block, params in built_in.items())],
        }

    def paths(self, settings: Mapping[str, Any]) -> dict[str, list[str]]:
        """參數或出場設定 → 在 `strategy_spec` 裡的位置；進場與出場都用到的參數有兩個位置。"""
        places = {"entry": "entry", "exit": "exits.0", "rank": "ranking", "weight": "weight"}
        found: dict[str, list[str]] = {name: [] for name in self.definition.params}
        for method, used in self.definition.uses.items():
            for name in used:
                found[name].append(f"{places[method]}.{name}")
        blocks = list(dict.fromkeys(SETTINGS[name].block for name in settings))
        return found | {name: [f"exits.{blocks.index(SETTINGS[name].block) + 1}.{SETTINGS[name].key}"] for name in settings}
