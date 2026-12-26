"""已保存的結果：`history`、`show`、`compare`。只讀檔案，不載入行情。"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from kstock.backtest.cli import optimize, report, store
from kstock.backtest.cli.store import Saved
from kstock.backtest.cli.text import Say, Section, Table, number, percent, share, table_text, to_text
from kstock.backtest.strategy.errors import StrategyProblem
from kstock.config.settings import Settings

KINDS = {"backtest": "回測", "optimization": "最佳化"}


def sections(saved: Saved) -> list[Section]:
    render = optimize.sections if saved.meta["kind"] == "optimization" else report.sections
    return render(saved.meta, saved.config(), saved.result())


# ---------------------------------------------------------------- history


def history(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    runs = store.history(settings, args.strategy)
    if not runs:
        whose = f"「{args.strategy}」" if args.strategy else ""
        print(f"{whose}還沒有任何結果；用 kbt run <策略> 產生（位置：{store.backtests_dir(settings)}）")
        return 0
    rows = []
    for run in runs:
        meta, shown = run.meta, run.meta["headline"]
        kind = KINDS[meta["kind"]] + ("（未跑完）" if meta["state"] == "partial" else "")
        rows.append([
            run.id, kind, meta["universe_label"], f"{meta['period']['start']}～{meta['period']['end']}", percent(shown["annual_return"]),
            percent(shown["excess_annual_return"]), number(shown["sharpe"]), share(shown["max_drawdown"]), _count(shown["closed_trades"]),
        ])
    print("\n".join(table_text(Table(
        ["編號", "種類", "股票", "期間", "淨年化", "超額", "Sharpe", "最大回撤", "交易"], rows, left=frozenset({1, 2, 3}),
    ), indent="")))
    print("\n報酬已扣成本；超額是與 TAIEX 含息報酬指數相比。最佳化顯示的是最佳組合在保留期的數字。")
    return 0


def _count(value: int | None) -> str:
    return "—" if value is None else f"{value:,}"


# ---------------------------------------------------------------- show

_SHOWN = ("代碼", "名稱", "買進日", "買進價", "買進股數", "賣出日", "賣出價", "賣出原因", "持有交易日", "淨損益", "淨報酬率")


def show(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    saved = store.find(settings, args.run)
    if not (args.trades or args.symbol):
        print(to_text(sections(saved)), end="")
        print(f"\n資料夾：{saved.path}")
        return 0
    trades = saved.trades()
    if args.symbol:
        trades = [row for row in trades if row["代碼"] == args.symbol]
        if not trades:
            raise StrategyProblem(f"{saved.id} 沒有買過 {args.symbol}")
    print(f"{saved.id}：{len(trades):,} 筆")
    if trades:
        left = frozenset(_SHOWN.index(name) for name in ("名稱", "買進日", "賣出日", "賣出原因"))
        print("\n".join(table_text(Table(_SHOWN, [[_cell(name, row) for name in _SHOWN] for row in trades], left))))
    print(f"\n全部欄位：{saved.path / 'trades.csv'}")
    return 0


def _cell(name: str, row: Mapping[str, str]) -> str:
    text = row[name]
    if row["狀態"] == "持有中" and name in ("賣出日", "賣出價", "賣出原因"):
        return {"賣出原因": "持有中"}.get(name, "")
    if text == "":
        return "—"
    if name == "淨報酬率":
        return percent(float(text), 2)
    if name == "淨損益":
        return f"{float(text):+,.0f}"
    return f"{float(text):,.0f}" if name == "買進股數" else f"{float(text):,.2f}" if name in ("買進價", "賣出價") else text


# ---------------------------------------------------------------- compare


def _setting(name: str) -> Callable[[Saved], object]:
    return lambda run: run.config()[name]


# 這些不同時，績效的差距不能歸因於策略
_BASIS: dict[str, Callable[[Saved], object]] = {
    "種類": lambda run: KINDS[run.meta["kind"]],
    "期間": lambda run: run.meta["period"],
    "股票範圍": lambda run: run.meta["universe"],
    "成交方式": lambda run: {"price_limits": False} | run.config()["execution"],
    "成本": _setting("cost"),
    "資金": _setting("capital_twd"),
    "資料版本": lambda run: run.meta["data_version"],
    "計算規則版本": lambda run: run.meta["rules_version"],
}


def compare(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    runs = [store.find(settings, given) for given in args.runs]
    if len({run.id for run in runs}) < 2:
        raise StrategyProblem("至少要兩份不同的結果才能比較")
    names = [chr(ord("A") + i) for i in range(len(runs))]
    print(to_text([
        Section("比較對象", [f"{name}：{run.id}（{KINDS[run.meta['kind']]}，{run.meta['universe_label']}）" for name, run in zip(names, runs, strict=True)]),
        Section("設定", [Table(["", *names], _settings(runs), frozenset(range(1, len(runs) + 1)))]),
        Section("淨績效（已扣成本；最佳化為保留期）", [Table(["", *names], _figures(runs))]),
        Section("注意", _cautions(runs)),
    ]), end="")
    return 0


def _settings(runs: Sequence[Saved]) -> list[list[str]]:
    configs = [run.config() for run in runs]
    return [
        ["期間", *(f"{run.meta['period']['start']}～{run.meta['period']['end']}" for run in runs)],
        ["參數", *(report.params_text(config["params"]) for config in configs)],
        ["出場設定", *(report.exits_text(config["exits"]) for config in configs)],
        ["成交", *(report.execution_text(config["execution"]) for config in configs)],
        ["最多持有", *(f"{config['max_positions']} 檔" for config in configs)],
        ["每檔金額", *(report.sizing_text(config, run.meta["fields"]) for config, run in zip(configs, runs, strict=True))],
        ["策略程式", *(run.meta["strategy_sha256"][:8] for run in runs)],
        ["資料版本", *(run.meta["data_version"] for run in runs)],
    ]


def _figures(runs: Sequence[Saved]) -> list[list[str]]:
    shown: list[dict[str, Any]] = [run.meta["headline"] for run in runs]
    return [
        ["年化報酬", *(percent(h["annual_return"]) for h in shown)],
        ["超額（對 TAIEX 含息）", *(percent(h["excess_annual_return"]) for h in shown)],
        ["Sharpe", *(number(h["sharpe"]) for h in shown)],
        ["最大回撤", *(share(h["max_drawdown"]) for h in shown)],
        ["總報酬", *(percent(h["total_return"]) for h in shown)],
        ["完整交易", *(_count(h["closed_trades"]) for h in shown)],
    ]


def _cautions(runs: Sequence[Saved]) -> list[str]:
    differ = [name for name, get in _BASIS.items() if any(get(run) != get(runs[0]) for run in runs[1:])]
    out = [f"{'、'.join(differ)}不同，績效的差距不完全來自策略，不能直接比高低。"] if differ else []
    if any(run.meta["state"] == "partial" for run in runs):
        out.append("有最佳化沒有跑完，只含已完成的組合。")
    return [*out, "試過越多組、挑最好的一組，數字越可能只是運氣；決定採用前，要看沒有拿來挑選的期間（kbt optimize 的保留期）。"]
