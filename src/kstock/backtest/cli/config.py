"""策略資料夾與 `config.toml`：找檔案、檢查欄位、套用指令上的覆寫。

覆寫順序：指令選項 ＞ `config.toml` ＞ `strategy.py` 的預設值。
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from kstock.backtest.blocks.base import REGISTRY
from kstock.backtest.blocks.check import SpecError
from kstock.backtest.strategy.errors import StrategyProblem, suggest
from kstock.backtest.strategy.loader import FILE_NAME, REENTRY, SETTINGS, Definition, check_order, check_setting, complete_exits, load, turned_off
from kstock.backtest.strategy.params import Parameter
from kstock.config.settings import Settings

CONFIG_NAMES = ("config.toml", "config.json")  # .json 是結果資料夾裡補齊預設值的完整設定
START = "2013-01-01"
OPTIMIZE_KEYS = (
    "objective", "params", "holdout_years", "walk_forward", "train_years", "test_years", "min_trades", "max_drawdown", "max_trials", "seed",
)
_TABLES: dict[str, tuple[str, ...] | None] = {
    "period": ("start", "end"),
    "execution": ("price", "lot", "slippage_bps", "price_limits"),
    "cost": ("commission_discount", "min_commission_twd"),
    "params": None,  # 由策略決定
    "exits": (*SETTINGS, "reentry"),
    "optimize": OPTIMIZE_KEYS,
    "stocks": ("symbols",),
}
_TOP = ("capital_twd", "max_positions", "max_weight")
_NAMED = re.compile(r"(top|liquid)([0-9]{1,6})")
_SYMBOL_FORMS = '["2330", "2317"]（自己指定，最多 50 檔）、"top100"（市值前 100 名）、"liquid100"（成交金額前 100 名）、"all"（全部上市櫃普通股）'


# ---------------------------------------------------------------- 找到策略資料夾


@dataclass(frozen=True)
class Folder:
    name: str
    path: Path


def strategies_dir(settings: Settings) -> Path:
    return settings.project_root / "strategy"


def strategy_names(settings: Settings) -> list[str]:
    """有 `strategy.py` 的資料夾；其他（例如 qlab 的因子與報告）一律略過。"""
    return sorted(path.parent.name for path in strategies_dir(settings).glob(f"*/{FILE_NAME}"))


def locate(target: str, settings: Settings) -> Folder:
    """`target` 是 `strategy/` 底下的名稱，或資料夾路徑（包括先前的結果）。"""
    named = strategies_dir(settings) / target
    path = named if named.is_dir() else Path(target)
    if not path.is_dir():
        names = strategy_names(settings)
        listed = f"目前有：{'、'.join(names)}" if names else "目前沒有策略，可以用 kbt new <名稱> 建立"
        raise StrategyProblem(f"找不到策略「{target}」（找過 {named} 與 {path.absolute()}）；{listed}")
    path = path.resolve()
    if not (path / FILE_NAME).is_file():
        raise StrategyProblem(f"{path} 裡沒有 {FILE_NAME}，不是策略資料夾")
    record = path / "run.json"  # 結果資料夾：沿用當時的策略名稱
    name = json.loads(record.read_text(encoding="utf-8"))["strategy"] if record.is_file() else path.name
    return Folder(name, path)


def _config_path(folder: Folder, given: str | None) -> Path:
    if given is None:
        found = [folder.path / name for name in CONFIG_NAMES if (folder.path / name).is_file()]
        if not found:
            raise StrategyProblem(f"{folder.path} 裡沒有 {CONFIG_NAMES[0]}；請建立一份，或用 --config 指定")
        return found[0]
    for path in (Path(given), folder.path / given):
        if path.is_file():
            return path
    raise StrategyProblem(f"找不到設定檔 {given}")


# ---------------------------------------------------------------- 讀設定檔


def read(path: Path) -> dict[str, Any]:
    """回傳每個表都有的字典；不認得的欄位直接拒絕，不默默忽略。"""
    try:
        text = path.read_text(encoding="utf-8")
        raw = json.loads(text) if path.suffix == ".json" else tomllib.loads(text)
    except (tomllib.TOMLDecodeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise StrategyProblem(f"{path} 格式錯誤：{exc}") from None
    config: dict[str, Any] = {name: {} for name in _TABLES}
    for key, value in raw.items():
        if key in _TOP:
            config[key] = value
        elif key not in _TABLES:
            hint = "symbols 要寫在 [stocks] 底下" if key == "symbols" else suggest(key, [*_TOP, *(f"[{name}]" for name in _TABLES)])
            raise StrategyProblem(f"{path} 沒有 {key} 這個欄位；{hint}")
        elif not isinstance(value, dict):
            raise StrategyProblem(f"{path} 的 {key} 要寫成 [{key}] 表格")
        else:
            allowed = _TABLES[key]
            for name in value:
                if allowed is not None and name not in allowed:
                    raise StrategyProblem(f"{path} 的 [{key}] 沒有 {name} 這個欄位；{suggest(name, allowed)}")
            config[key] = dict(value)
    for name, value in config["period"].items():
        if isinstance(value, date):  # TOML 的日期可以不加引號
            config["period"][name] = value.isoformat()
    return config


# ---------------------------------------------------------------- 股票


def universe_call(symbols: object) -> dict[str, Any]:
    """`symbols` 的寫法 → 內建的宇宙積木。"""
    if isinstance(symbols, str):
        if symbols == "all":
            return {"block": "all_common", "params": {}}
        if match := _NAMED.fullmatch(symbols):
            block, count = {"top": "mcap_top", "liquid": "liquidity_top"}[match[1]], int(match[2])
            limit = REGISTRY[block].params["n"]
            if not limit.min <= count <= limit.max:
                raise StrategyProblem(f"「{symbols}」的檔數必須介於 {limit.min}～{limit.max}")
            return {"block": block, "params": {"n": count} | ({"days": 20} if block == "liquidity_top" else {})}
        listed = f"；只要一檔也要寫成清單，例如 [\"{symbols}\"]" if re.fullmatch(r"[0-9]{4}[0-9A-Z]{0,2}", symbols) else ""
        raise StrategyProblem(f"認不得「{symbols}」{listed}。可用的寫法：{_SYMBOL_FORMS}")
    if not isinstance(symbols, list) or not symbols:
        raise StrategyProblem(f"要寫清單或名稱。可用的寫法：{_SYMBOL_FORMS}")
    for symbol in symbols:
        if not isinstance(symbol, str):
            raise StrategyProblem(f"代碼要加引號：\"{symbol}\"")
        if _NAMED.fullmatch(symbol) or symbol == "all":
            raise StrategyProblem(f"清單與名稱不能混用：「{symbol}」要單獨寫，不放在清單裡")
        if not re.fullmatch(r"[0-9]{4}[0-9A-Z]{0,2}", symbol):
            raise StrategyProblem(f"代碼格式不正確：{symbol}")
    unique = sorted(set(symbols))
    limit = int(REGISTRY["symbols"].params["symbols"].max)
    if len(unique) > limit:
        raise StrategyProblem(f"最多指定 {limit} 檔，收到 {len(unique)} 檔；要更多請用 \"top100\"、\"liquid100\" 或 \"all\"")
    return {"block": "symbols", "params": {"symbols": unique}}


# ---------------------------------------------------------------- 合併成一次要求


@dataclass(frozen=True)
class Request:
    """設定與覆寫都套用之後，要跑的內容；期間的結束日沒有指定時為 None，等讀到資料才知道。"""

    folder: Folder
    definition: Definition
    source: Path  # 設定檔
    symbols: str | list[str]
    universe: dict[str, Any]
    values: dict[str, Any]
    exits: dict[str, Any]  # 有設定的出場條件，順序固定
    reentry: str
    start: str
    end: str | None
    config: Mapping[str, Any]
    optimize: dict[str, Any] = field(default_factory=dict)

    def document(self, rules: Mapping[str, Any], start: str, end: str) -> dict[str, Any]:
        """`strategy_spec` 契約的內容。"""
        portfolio = {name: self.config[name] for name in ("max_positions", "max_weight") if name in self.config}
        capital = {"capital_twd": self.config["capital_twd"]} if "capital_twd" in self.config else {}
        return {
            "schema_version": 2,
            "name": self.folder.name[:60],
            "universe": self.universe,
            "period": {"start": start, "end": end},
            **rules,
            "portfolio": {**portfolio, "reentry": self.reentry},
            "execution": self.config["execution"],
            "cost": self.config["cost"],
            **capital,
        }

    def complete(self, spec: Mapping[str, Any]) -> dict[str, Any]:
        """補齊預設值的設定，內容足以重跑；格式與 `config.toml` 相同。"""
        return {
            "capital_twd": spec["capital_twd"],
            "max_positions": spec["portfolio"]["max_positions"],
            **({"max_weight": limit} if (limit := spec["portfolio"]["max_weight"]) else {}),
            "stocks": {"symbols": self.symbols},
            "period": spec["period"],
            "execution": spec["execution"],
            "cost": {name: spec["cost"][name] for name in _TABLES["cost"]},
            "params": self.values,
            # 沒有用到的主設定寫 false，它們的附屬參數不列
            "exits": {**{n: self.exits.get(n, False) for n, s in SETTINGS.items() if s.main or n in self.exits}, "reentry": self.reentry},
            **({"optimize": self.optimize} if self.optimize else {}),
        }


def build(target: str, settings: Settings, *, config: str | None = None, overrides: Mapping[str, Any] | None = None,
          assignments: Sequence[str] = ()) -> Request:
    """`overrides`：`symbols`、`start`、`end`、`capital_twd`、`slippage_bps`、`price_limits`、`max_weight`；`assignments`：`--set` 的內容。"""
    folder = locate(target, settings)
    definition = load(folder.path / FILE_NAME)
    path = _config_path(folder, config)
    given = read(path)
    changed = {name: value for name, value in (overrides or {}).items() if value is not None}

    if "symbols" in changed:
        listed = list(changed["symbols"])
        given["stocks"]["symbols"] = listed[0] if len(listed) == 1 and (listed[0] == "all" or _NAMED.fullmatch(listed[0])) else listed
        where = "--symbols"
    else:
        where = f"{path} 的 [stocks] symbols"
    if "symbols" not in given["stocks"]:
        raise StrategyProblem(f"{where} 沒有填。可用的寫法：{_SYMBOL_FORMS}")
    with _at(where):
        universe = universe_call(given["stocks"]["symbols"])
    for name in ("start", "end"):
        if name in changed:
            given["period"][name] = changed[name]
    given["execution"] |= {name: changed[name] for name in ("slippage_bps", "price_limits") if name in changed}
    given |= {name: changed[name] for name in ("capital_twd", "max_weight") if name in changed}
    if "max_weight" in given and "weight" not in definition.uses:
        source = "--max-weight" if "max_weight" in changed else f"{path} 的 max_weight"
        raise StrategyProblem(f"{source}：單檔上限要搭配 {definition.path} 裡的 weight 方法；沒有 weight 時每檔平均分配，上限不會有作用")

    values = {name: param.default for name, param in definition.params.items()}
    exits: dict[str, Any] = {n: v.default if isinstance(v, Parameter) else v for n, v in definition.settings.items()}
    off = {name for name in SETTINGS if getattr(definition.cls, name) is False}
    reentry = given["exits"].pop("reentry", definition.cls.reentry)
    if reentry not in REENTRY:
        raise StrategyProblem(f"{path} 的 [exits] reentry 必須是 {'、'.join(REENTRY)} 其中之一，收到 {reentry!r}")
    for where, name, value in (
        *((f"{path} 的 [params]", n, v) for n, v in given["params"].items()),
        *((f"{path} 的 [exits]", n, v) for n, v in given["exits"].items()),
        *(("--set", *assigned(text)) for text in assignments),
    ):
        with _at(where):
            if name in values:
                values[name] = definition.params[name].check(name, value)
            elif name in SETTINGS and not where.endswith("[params]"):
                if value is False:
                    turned_off(name)
                    exits.pop(name, None)
                    off.add(name)
                else:
                    exits[name] = check_setting(name, value)
            else:
                known = [*values, *(() if where.endswith("[params]") else SETTINGS)]
                raise StrategyProblem(f"策略沒有 {name} 這個參數；{suggest(name, known) if known else '這個策略沒有參數'}")
    exits = complete_exits(exits, off)
    if "rank_out" in exits and "rank" not in definition.uses:
        raise StrategyProblem(f"rank_out（跌出排名就賣）要搭配 {definition.path} 裡的 rank 方法")
    with _at(str(path)):
        check_order(definition.cls.ordered, values)
    return Request(
        folder, definition, path, given["stocks"]["symbols"], universe, values, exits, reentry,
        given["period"].get("start", START), given["period"].get("end"), given, given["optimize"],
    )


class _at:
    """在訊息前面加上出錯的位置。"""

    def __init__(self, where: str) -> None:
        self.where = where

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind: type | None, exc: BaseException | None, _: object) -> None:
        if isinstance(exc, StrategyProblem):
            raise StrategyProblem(f"{self.where}：{exc}") from None


def assigned(text: str) -> tuple[str, Any]:
    """`--set` 的一項。"""
    name, sign, raw = text.partition("=")
    if not sign or not name.strip():
        raise StrategyProblem(f"--set 要寫成 名稱=數值，例如 --set entry_n=30；收到 {text}")
    try:
        return name.strip(), tomllib.loads(f"v = {raw}")["v"]
    except tomllib.TOMLDecodeError:
        return name.strip(), raw.strip()  # 選項參數不必加引號


# ---------------------------------------------------------------- 引擎的錯誤 → 設定檔的欄位


def _field(loc: Sequence[str | int], request: Request) -> str:
    """`strategy_spec`／`optimize_spec` 的位置 → `config.toml` 的欄位名稱。"""
    parts = [str(part) for part in loc if part != "base"]
    head, rest = (parts[0], parts[1:]) if parts else ("", [])
    if head in ("period", "execution", "cost"):
        return f"[{head}] {rest[0]}" if rest else f"[{head}]"
    if head == "portfolio":
        return "[exits] reentry" if rest[:1] == ["reentry"] else rest[0] if rest else "max_positions"
    if head == "universe":
        return "[stocks] symbols"
    if head in ("validation", "constraints", "objective", "max_trials", "seed", "space", "ordered"):
        return f"[optimize] {rest[0] if head in ('validation', 'constraints') and rest else head if head not in ('space', 'ordered') else 'params'}"
    if head == "exits" and rest and rest[0] != "0":
        block = list(dict.fromkeys(SETTINGS[name].block for name in request.exits))[int(rest[0]) - 1]
        return f"[exits] {REGISTRY[block].setting_names.get(rest[-1], block)}"
    return f"[params] {rest[-1]}" if "params" in rest else head


_MESSAGES = {
    "greater_than_equal": "必須大於或等於 {ge:g}",
    "greater_than": "必須大於 {gt:g}",
    "less_than_equal": "必須小於或等於 {le:g}",
    "less_than": "必須小於 {lt:g}",
    "literal_error": "必須是 {expected} 其中之一",
    "value_error": "{error}",
}


def explain(exc: SpecError | ValidationError, request: Request) -> StrategyProblem:
    if isinstance(exc, SpecError):
        return StrategyProblem(f"{request.source} 的 {_field(exc.loc, request)}：{exc.reason}")
    first = exc.errors()[0]
    reason = _MESSAGES.get(first["type"], "型別不正確").format(**first.get("ctx", {})).replace(" or ", "、")
    return StrategyProblem(f"{request.source} 的 {_field(first['loc'], request)}：{reason}，收到 {first['input']!r}")
