"""`kbt optimize`：由參數宣告的範圍產生搜尋空間，交給引擎的最佳化，結果以樣本外為主。"""

from __future__ import annotations

import argparse
import itertools
import math
import signal
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from pydantic import ValidationError

from kstock.backtest.blocks.check import SpecError
from kstock.backtest.cli import commands, report, store
from kstock.backtest.cli.config import assigned, explain
from kstock.backtest.cli.session import Ready, Session, open_session
from kstock.backtest.cli.text import Say, Section, Table, number, percent, plain, share
from kstock.backtest.optimize.space import resolve_optimization
from kstock.backtest.strategy.errors import StrategyProblem, suggest
from kstock.backtest.strategy.loader import SETTINGS
from kstock.backtest.worker.engine import Finished, Stopped
from kstock.config.settings import Settings
from kstock.userstate.backtests.spec import OptimizeSpec

MAX_AXES, MAX_VALUES, MAX_TRIALS = 6, 200, 5000
OBJECTIVES = {"sharpe": "Sharpe", "annual_return": "年化報酬", "calmar": "Calmar", "sortino": "Sortino", "profit_factor": "獲利因子"}
_VALIDATION = ("holdout_years", "walk_forward", "train_years", "test_years")
_CONSTRAINTS = ("min_trades", "max_drawdown")


# ---------------------------------------------------------------- 搜尋空間


def axes(session: Session, chosen: list[str] | None, fixed: set[str]) -> tuple[dict[str, tuple[str, list]], list[str]]:
    """回傳（參數名稱 → 位置與候選值，沒有搜尋的原因）；`fixed` 是用 `--set` 固定的參數。"""
    request = session.request
    definition = request.definition
    paths = session.converted.paths(request.exits)
    known = {name: param for name, param in definition.searchable.items() if name in definition.params or name in request.exits}
    if chosen is not None:
        for name in chosen:
            if name not in known:
                hint = suggest(name, known) if known else "這個策略沒有可以搜尋的參數"
                raise StrategyProblem(f"不能搜尋 {name}；{hint}")
            if name in fixed:
                raise StrategyProblem(f"{name} 已經用 --set 固定，不能同時搜尋")
    found, skipped = {}, []
    for name in dict.fromkeys(chosen if chosen is not None else known):
        why = "已經用 --set 固定" if name in fixed else _unsearchable(paths[name]) or _split_order(definition, name, chosen, known)
        if why is None:
            values = known[name].candidates()
            if len(values) > MAX_VALUES:
                raise StrategyProblem(f"{definition.path} 的 {name} 有 {len(values):,} 個候選值，超過 {MAX_VALUES} 個；請加大 step 或縮小範圍")
            found[name] = (paths[name][0], values)
        elif chosen is not None:
            raise StrategyProblem(f"不能搜尋 {name}：{why}")
        else:
            skipped.append(f"沒有搜尋 {name}（固定為 {plain(request.values.get(name, request.exits.get(name)))}）：{why}")
    if not found:
        raise StrategyProblem("；".join(["沒有可以搜尋的參數", *skipped]) + "。請在 strategy.py 用 Int、Float 或 Choice 宣告參數")
    if len(found) > MAX_AXES:
        raise StrategyProblem(f"一次最多搜尋 {MAX_AXES} 個參數，現在有 {len(found)} 個；請用 --params 選擇，可用：{'、'.join(found)}")
    return found, skipped


def _unsearchable(places: list[str]) -> str | None:
    if not places:
        return "策略程式沒有用到"
    if len(places) > 1:
        return "同時用在多個方法（例如進場與出場），引擎一次只能改一處；要搜尋請拆成兩個參數"
    return None


def _split_order(definition: Any, name: str, chosen: list[str] | None, known: Mapping[str, Any]) -> str | None:
    """`ordered` 的兩個參數不在同一個方法時，引擎不會剔除順序相反的組合。"""
    for pair in definition.cls.ordered:
        if name in pair and not any(set(pair) <= set(used) for used in definition.uses.values()):
            return f"和 {pair[1] if name == pair[0] else pair[0]} 有大小順序，但用在不同的方法，無法保證順序"
    return None


def document(session: Session, base: Mapping[str, Any], space: Mapping[str, tuple[str, list]]) -> dict[str, Any]:
    given = session.request.optimize
    limit = given.get("max_trials", MAX_TRIALS)
    count = math.prod(len(values) for _, values in space.values())
    return {
        "schema_version": 1,
        "base": dict(base),
        "space": [{"path": path, "values": values} for path, values in space.values()],
        "method": "random" if isinstance(limit, int) and count > limit else "grid",
        "max_trials": limit,
        **{name: given[name] for name in ("objective", "seed") if name in given},
        "validation": {name: given[name] for name in _VALIDATION if name in given},
        "constraints": {name: given[name] for name in _CONSTRAINTS if name in given and given[name] is not False},
    }


def _resolved(session: Session, base: Mapping[str, Any], space: Mapping[str, tuple[str, list]]) -> dict[str, Any]:
    try:
        return resolve_optimization(OptimizeSpec.model_validate(document(session, base, space)), session.contracts)
    except (SpecError, ValidationError) as exc:
        raise explain(exc, session.request) from None


def _variants(session: Session, space: Mapping[str, tuple[str, list]]) -> tuple[dict[str, Any], ...]:
    """選項參數的每個選項走的程式可能不同，逐一檢查；數值參數在算出最佳組合後再檢查那一組。"""
    request = session.request
    return tuple(
        {**request.values, name: value}
        for name, (_, values) in space.items()
        if name in request.values and isinstance(values[0], str)
        for value in values
        if value != request.values[name]
    )


# ---------------------------------------------------------------- 執行


@contextmanager
def _interruptible(stop: threading.Event, say: Say) -> Iterator[None]:
    """第一次 Ctrl-C：不再開始新的組合，整理已完成的；第二次：直接放棄。"""

    def asked(*_: object) -> None:
        stop.set()
        signal.signal(signal.SIGINT, signal.default_int_handler)
        say("收到中斷，整理已完成的組合（再按一次 Ctrl-C 直接放棄）")

    before = signal.signal(signal.SIGINT, asked)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def _progress(say: Say, stop: threading.Event) -> Any:
    started: list[float] = []

    def show(done: int, total: int, label: str) -> None:
        if stop.is_set():
            return
        if not started and total:
            started.append(time.monotonic())
        if total and label == "逐組回測":
            if done % max(1, total // 100) and done != total:
                return
            left = f"，約剩 {(time.monotonic() - started[0]) / done * (total - done):.0f} 秒" if 0 < done < total else ""
            say(f"{label} {done:,}/{total:,}{left}")
        else:
            say(label)

    return show


def optimize(args: argparse.Namespace, settings: Settings, say: Say, command: str) -> int:
    asked = commands.request(args, settings)
    chosen = args.params or asked.optimize.get("params")
    if chosen is not None and (not isinstance(chosen, list) or not all(isinstance(name, str) for name in chosen)):
        raise StrategyProblem(f'{asked.source} 的 [optimize] params 要寫成清單，例如 ["entry_n", "exit_n"]')
    stop = threading.Event()
    with open_session(settings, asked, say, workers=args.workers) as session:
        space, skipped = axes(session, chosen, {assigned(text)[0] for text in args.set or ()})
        _resolved_early(session, space)
        used: list[dict[str, Any]] = []

        def work(ready: Ready) -> Finished:
            used[:] = [_resolved(session, ready.spec, space)]
            with _interruptible(stop, say):
                return session.engine.execute("optimization", used[0], _progress(say, stop), stop)

        try:
            ready, finished = session.stable(work, _variants(session, space))
        except Stopped:
            raise KeyboardInterrupt from None  # 一組都還沒完成
        result, names = finished.result, {path: name for name, (path, _) in space.items()}
        best = result["best"]
        if best is not None:
            found = {names[path]: value for path, value in best["params"].items()}
            session.confirm({name: found.get(name, value) for name, value in asked.values.items()}, ready.spec)
        universe = ready.spec["universe"]
        holdout = result["periods"]["holdout"] if best and best["holdout"] else None
        if holdout:
            result["holdout_views"] = 1 + earlier_holdouts(settings, universe, holdout, result)
        settled = used[0]
        completed = asked.complete(ready.spec) | {
            "optimize": {
                "params": list(space), "objective": settled["objective"], "max_trials": settled["max_trials"], "seed": settled["seed"],
                **settled["validation"], **{name: value for name, value in settled["constraints"].items() if value is not None},
            }
        }
        record = commands.meta("optimization", session, ready, finished, command, _headline(result)) | {
            "axes": names, "method": settled["method"], "holdout": holdout,
        }
        record["notes"] = [*record["notes"], *skipped]
        commands.deliver(args, session, record, completed, result, sections(record, completed, result), None)
    return 130 if finished.partial else 0


def _resolved_early(session: Session, space: Mapping[str, tuple[str, list]]) -> None:
    """格式錯誤不必等讀完行情才說。"""
    request = session.request
    base = session.document(request.start, request.end or request.start)
    try:
        OptimizeSpec.model_validate(document(session, base, space))
    except ValidationError as exc:
        raise explain(exc, request) from None


def earlier_holdouts(settings: Settings, universe: Mapping[str, Any], holdout: Mapping[str, str], result: Mapping[str, Any]) -> int:
    """本機先前有幾次最佳化看過重疊的保留期；規則同回測服務。同樣設定與資料重跑不會看到新東西，不重複計。"""
    seen = {
        (run.meta["spec_hash"], run.meta["data_version"])
        for run in store.history(settings)
        if run.meta["kind"] == "optimization" and run.meta["universe"] == universe and (span := run.meta["holdout"])
        and span["start"] <= holdout["end"] and span["end"] >= holdout["start"]
    }
    return len(seen - {(result["spec_hash"], result["data_version"])})


# ---------------------------------------------------------------- 報告


def _headline(result: Mapping[str, Any]) -> dict[str, Any]:
    """清單與比較用保留期的數字；沒有保留期就留空，不拿樣本內充數。"""
    best = result["best"] or {}
    shown = best.get("holdout") or {}
    market = best.get("holdout_benchmark")
    annual = shown.get("annual_return")
    return {
        **{name: shown.get(name) for name in ("annual_return", "sharpe", "max_drawdown", "total_return", "closed_trades")},
        "excess_annual_return": None if annual is None or market is None else annual - market,
    }


def _span(period: Mapping[str, str] | None) -> str:
    return f"{period['start']}～{period['end']}" if period else "沒有"


def _named(params: Mapping[str, Any] | None, names: Mapping[str, str]) -> str:
    return report.params_text({names[path]: value for path, value in params.items()}) if params else "空手（沒有合格的組合）"


def sections(meta: Mapping[str, Any], config: Mapping[str, Any], result: Mapping[str, Any]) -> list[Section]:
    names, periods, best = meta["axes"], result["periods"], result["best"]
    asked = config["optimize"]
    searched = [f"{names[axis['path']]}（{_values(axis['values'])}）" for axis in result["axes"]]
    limit = f"，最大回撤不超過 {asked['max_drawdown']:.0%}" if "max_drawdown" in asked else ""
    out = [
        Section("口徑", [
            *report.conventions(meta, config),
            f"股票：{meta['universe_label']}",
            f"搜尋期：{_span(periods['search'])}；保留期：{_span(periods['holdout'])}（搜尋時完全沒有用到）",
            f"搜尋：{'、'.join(searched)}",
            f"沒有搜尋的設定：{_fixed(config, names.values())}",
            f"目標：{OBJECTIVES[result['objective']]} 最高，且完整交易至少 {asked['min_trades']} 筆{limit}",
            f"{'隨機抽樣' if meta['method'] == 'random' else '全部組合'}：預定 {result['planned']:,} 組，完成 {result['completed']:,} 組，"
            f"參數互相矛盾而略過 {result['invalid']:,} 組{'（中途停止）' if result['partial'] else ''}",
        ]),
        Section("樣本外績效（主結論，已扣成本）", [_outside(result), *_cautions(result)]),
    ]
    if best:
        out.append(Section("最佳參數", [
            _named(best["params"], names),
            f"樣本內（只供對照，一定偏高）：年化 {percent(best['in_sample']['annual_return'])}、Sharpe {number(best['in_sample']['sharpe'])}、"
            f"最大回撤 {share(best['in_sample']['max_drawdown'])}、完整交易 {best['in_sample']['closed_trades']:,} 筆",
            "不會自動改檔；決定採用再貼進 config.toml：",
            *(f"　{line}" for line in snippet({names[path]: value for path, value in best["params"].items()})),
        ]))
    if walk := result["walk_forward"]:
        out.append(Section("滾動驗證各段", [Table(
            ["測試期", "訓練期選出的參數", "策略", "TAIEX 含息", "完整交易"],
            [[_span(w["test"]), _named(w["params"], names), percent(w["test_return"]), percent(w["test_benchmark_return"]), f"{w['test_closed_trades']:,}"]
             for w in walk["windows"]],
            left=frozenset({1}),
        )]))
    out.append(Section(f"搜尋期前 10 組（樣本內，共 {result['completed']:,} 組）", [Table(
        ["名次", "參數", "年化", "Sharpe", "最大回撤", "完整交易", "合格"],
        [[str(t["rank"]), _named(t["params"], names), percent(t["metrics"]["annual_return"]), number(t["metrics"]["sharpe"]),
          share(t["metrics"]["max_drawdown"]), f"{t['metrics']['closed_trades']:,}", "是" if t["eligible"] else "否"] for t in result["trials"][:10]],
        left=frozenset({1}),
    )]))
    out.append(Section("注意與限制", [
        *report.notes(meta, config), "保留期的查看次數只算本機 data/backtests/ 裡的紀錄，不含網頁上的，也不含 --no-save 的。", *result["limitations"],
    ]))
    return out


def _values(values: list) -> str:
    """等間隔的數字只寫頭尾與間隔。"""
    if len(values) > 3 and not isinstance(values[0], str):
        steps = [b - a for a, b in itertools.pairwise(values)]
        if max(steps) - min(steps) < 1e-9:
            return f"{plain(values[0])}～{plain(values[-1])}，間隔 {plain(round(steps[0], 10))}"
    return "、".join(plain(value) for value in values)


def _fixed(config: Mapping[str, Any], searched: Any) -> str:
    kept = {name: value for name, value in config["params"].items() if name not in searched}
    exits = {name: value for name, value in config["exits"].items() if name not in searched}
    return f"參數 {report.params_text(kept)}；出場 {report.exits_text(exits)}"


def _outside(result: Mapping[str, Any]) -> Table:
    best, walk, periods = result["best"], result["walk_forward"], result["periods"]
    rows = []
    for name, span, metrics, market in (
        ("保留期", periods["holdout"], best and best["holdout"], best and best["holdout_benchmark"]),
        ("滾動驗證", walk and {"start": walk["windows"][0]["test"]["start"], "end": walk["windows"][-1]["test"]["end"]},
         walk and walk["metrics"], walk and walk["benchmark_annual_return"]),
    ):
        if not metrics:
            rows.append([name, _span(span), *["—"] * 6])
            continue
        annual = metrics["annual_return"]
        rows.append([
            name, _span(span), percent(annual), percent(market), percent(None if market is None else annual - market),
            number(metrics["sharpe"]), share(metrics["max_drawdown"]), f"{metrics['closed_trades']:,}",
        ])
    return Table(["", "期間", "年化", "TAIEX 含息", "超額", "Sharpe", "最大回撤", "完整交易"], rows, left=frozenset({1}))


def _cautions(result: Mapping[str, Any]) -> list[str]:
    """這次結果能相信到什麼程度；判斷標準與網頁相同。"""
    best, walk, views = result["best"], result["walk_forward"], result["holdout_views"]
    if not best:
        return ["沒有任何一組符合條件；請放寬 min_trades 或 max_drawdown，或拉長期間。"]
    out = []
    if best["holdout"] and best["holdout_benchmark"] is not None and best["holdout"]["annual_return"] < best["holdout_benchmark"]:
        out.append("✗ 最佳組合在保留期輸給大盤。")
    if walk and walk["benchmark_annual_return"] is not None and walk["metrics"]["annual_return"] < walk["benchmark_annual_return"]:
        out.append("✗ 滾動驗證輸給大盤。")
    if luck := result["deflated_sharpe"]:
        passed = "✓ 通過" if luck["significant"] else "✗ 沒有通過"
        out.append(f"{passed}運氣檢定：試了 {luck['trials']:,} 組，純靠運氣也可能出現 {luck['expected_max']:.2f} 的 Sharpe；"
                   f"真實 Sharpe 大於它的機率 {luck['probability']:.0%}（門檻 95%）。")
    if (near := result["stability"]) and near["neighbor_median"] is not None:
        verdict = "✗ 差很多，最佳點可能只是碰巧" if near["warning"] else "✓ 差不多"
        out.append(f"{verdict}：最佳點的 {OBJECTIVES[result['objective']]} 是 {near['best']:.2f}，相鄰 {near['neighbors']} 組的中位數 {near['neighbor_median']:.2f}。")
    if views > 1:
        out.append(f"✗ 第 {views} 次查看重疊的保留期，它不再是全新的資料。")
    elif views == 1:
        out.append("✓ 第一次查看這段保留期。")
    return out


def snippet(best: Mapping[str, Any]) -> list[str]:
    """可以貼進 config.toml 的內容。"""

    def line(name: str, value: object) -> str:
        return f'{name} = "{value}"' if isinstance(value, str) else f"{name} = {plain(value)}"

    out = []
    for table, wanted in (("params", False), ("exits", True)):
        lines = [line(name, value) for name, value in best.items() if (name in SETTINGS) is wanted]
        out += [f"[{table}]", *lines] if lines else []
    return out

