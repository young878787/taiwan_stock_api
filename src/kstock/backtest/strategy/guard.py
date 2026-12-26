"""回測前的檢查：記錄用到的欄位、輸出格式、進出場同時成立，以及偷看未來。

偷看未來的檢查：把資料截到較早的某一天重算，當天與更早的結果只要有一格不同，就代表用了之後的資料。
截在訊號剛改變的日子最容易抓到，所以一半的截斷點選在那裡、一半平均分布。
這能抓到多數錯誤，不能證明絕對沒有；尤其抓不到「拿之後才入選的公司一起比較」（要用 data.members）。
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from kstock.backtest.blocks.evaluate import Evaluator, compute
from kstock.backtest.panel import Panel, View
from kstock.backtest.strategy.convert import NUMERIC, Converted
from kstock.backtest.strategy.errors import StrategyProblem

VERSION = 1  # 檢查方式改變時加一，先前通過的紀錄就不再算數
SLOW_S = 10.0
# 檔數上限 → 截斷次數：檔數少時一次只看得到幾格，要多截幾次；檔數多時每次都看得到幾千格
_CUTS = ((50, 40), (500, 12), (10**9, 4))


@dataclass(frozen=True)
class Inspection:
    fields: dict[str, list[str]]
    notes: list[str]


def truncated(panel: Panel, rows: int) -> Panel:
    """只有前 `rows` 個交易日的面板。鎖與快取都是新的：沿用原面板的鎖，讀欄位時會自己等自己。"""

    def loader(_: Panel, name: str) -> dict[str, np.ndarray]:
        return {name: panel.extra(name)[:rows]}

    daily = {name: getattr(panel, name)[:rows] for name in ("open", "high", "low", "close", "factor", "listed", "final", "benchmark")}
    return replace(panel, days=panel.days[:rows], loader=loader, _extra={}, _lock=threading.Lock(), **daily)


def inspect_strategy(
    converted: Converted,
    evaluator: Evaluator,
    universe_call: Mapping[str, Any],
    values: Mapping[str, Any],
    rows: tuple[int, int],
    progress: Callable[[str], None] = lambda _: None,
) -> Inspection:
    """用一組參數檢查；不過就丟 `StrategyProblem`。"""
    universe = evaluator.universe(universe_call, *rows)
    timeframe = converted.definition.cls.timeframe
    columns = universe.view.columns
    blocks = {name: converted.block(name) for name in converted.methods}
    calls = {name: converted.call(name, values)["params"] | ({"order": "high"} if name == "rank" else {}) for name in blocks}

    def run(panel: Panel) -> dict[str, np.ndarray]:
        """各方法互不相依，同時算；錯誤依方法的順序丟出，訊息才固定。"""
        with ThreadPoolExecutor(max_workers=len(blocks), thread_name_prefix="guard") as pool:
            waiting = {
                name: pool.submit(compute, block, View(panel, columns, timeframe if name == "entry" else "1d"), calls[name])
                for name, block in blocks.items()
            }
            return {name: future.result() for name, future in waiting.items()}

    progress("檢查策略：計算訊號")
    started = time.monotonic()
    full = run(evaluator.panel)
    spent = time.monotonic() - started

    bars = View(evaluator.panel, columns, timeframe)
    if "weight" in full:
        _any_weight(converted, full["weight"], universe.member, rows)
    notes = _overlap(full, bars, universe.member, rows)
    if spent > SLOW_S:
        notes.append(f"策略算一次要 {spent:.0f} 秒；逐檔寫迴圈會很慢，請改用整個矩陣一次算完的寫法（ta 或 numpy）。")

    cuts = _cuts(full, bars, rows, len(columns) if columns is not None else evaluator.panel.shape[1])
    for i, bar in enumerate(cuts, start=1):
        progress(f"檢查策略：有沒有偷看未來 {i}/{len(cuts)}")
        until = int(bars.signal_rows[bar]) + 1
        for name, short in run(truncated(evaluator.panel, until)).items():
            _compare(converted, evaluator.panel, universe.columns, name, full[name], short, bars, until)
    return Inspection(converted.fields(), notes)


def _cuts(full: Mapping[str, np.ndarray], bars: View, rows: tuple[int, int], count: int) -> list[int]:
    """截斷點（K 棒的位置），由早到晚；都落在回測期間內，而且之後至少還有一根。"""
    first, last = np.searchsorted(bars.signal_rows, rows)
    usable = np.arange(first, min(last, bars.starts.size - 1))
    if not usable.size:
        return []
    limit = next(times for size, times in _CUTS if count <= size)
    turned = np.zeros(bars.starts.size, dtype=np.bool_)
    for name in ("entry", "exit"):
        if name in full:
            state = full[name] if name == "entry" else full[name][bars.signal_rows]
            turned[1:] |= (state[1:] != state[:-1]).any(axis=1)
    picked = set()
    for pool in (usable[turned[usable]], usable):
        if pool.size:
            picked.update(pool[np.linspace(0, pool.size - 1, limit // 2).astype(int)].tolist())
    return sorted(picked)


def _compare(
    converted: Converted, panel: Panel, columns: np.ndarray, name: str, full: np.ndarray, short: np.ndarray, bars: View, until: int
) -> None:
    before = full[: short.shape[0]]
    if name in NUMERIC:
        # 數字可能帶有加總順序的捨入誤差，差在第 9 位以後不算
        differ = ~(np.isclose(before, short, rtol=1e-9, atol=0.0) | (np.isnan(before) & np.isnan(short)) | (before == short))
    else:
        differ = before != short
    if not differ.any():
        return
    row, col = (int(v[-1]) for v in np.nonzero(differ))
    days = bars.signal_rows if name == "entry" else np.arange(len(panel.days))
    if name in NUMERIC:
        change = f"{NUMERIC[name]}是 {short[row, col]:g}，加入之後的資料卻變成 {before[row, col]:g}"
    else:
        says = {True: "成立", False: "不成立"}
        change = f"結果是「{says[bool(short[row, col])]}」，加入之後的資料卻變成「{says[bool(before[row, col])]}」"
    raise StrategyProblem(
        f"{converted.definition.path}（{name}）偷看了未來的資料：{panel.symbols[columns[col]]} 在 {panel.days[days[row]]}，"
        f"只看 {panel.days[until - 1]} 以前的資料時{change}。常見原因：往前位移（例如 np.roll 用負數）、"
        "用整段期間的平均或標準差做標準化"
    )


def _any_weight(converted: Converted, weight: np.ndarray, member: np.ndarray, rows: tuple[int, int]) -> None:
    """期間內名單裡沒有一格大於 0，就一檔都買不到；多半是欄位沒有資料或天數設太長。"""
    period = slice(rows[0], rows[1] + 1)
    if not (weight[period][member[period]] > 0).any():
        raise StrategyProblem(f"{converted.definition.path}（weight）：期間內全部是 NaN 或 ≤ 0，一檔都不會買；1 是平均分配的一份")


def _overlap(full: Mapping[str, np.ndarray], bars: View, member: np.ndarray, rows: tuple[int, int]) -> list[str]:
    if "exit" not in full:
        return []
    at = bars.signal_rows[(bars.signal_rows >= rows[0]) & (bars.signal_rows <= rows[1])]
    entry = bars.expand(full["entry"])[at] & member[at]
    both = int((entry & full["exit"][at]).sum())
    if not both:
        return []
    return [
        f"進場與出場條件有 {both:,} 次在同一天同時成立（占進場成立的 {both / max(int(entry.sum()), 1):.1%}）："
        "會先買進，再於下一個訊號日賣出。請確認這是你要的，或讓 entry 排除 exit 的條件。"
    ]
