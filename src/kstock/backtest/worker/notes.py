"""結果頁的限制事項：固定的口徑，加上這一次特有的資料限制。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

import numpy as np

from kstock.backtest.panel import Panel
from kstock.backtest.panel.fields import FIELDS
from kstock.backtest.sim.core import DELISTED
from kstock.userstate.backtests.catalog import StrategyCatalog

_FIXED = (
    "策略觸發就成交：未考慮漲跌停與單量能否成交，漲停追價與小型股的績效會高估；可以提高滑價做保守測試。",
    "處置股、全額交割股沒有歷史名單，未建模；賣出款當天就用來買進（T+2 交割可抵沖，前提是券商同意）。",
    "股利以除息日再投入計，未扣股利所得稅與二代健保補充保費。",
)
_UNTESTED = "參數由使用者指定，未做樣本外驗證；反覆調整後挑最好的一組會高估績效。"
_COVERAGE_SLACK = timedelta(days=92)  # 全市場的除權息事件每一季都有
_EDGE_SLACK = timedelta(days=10)  # 要求的日期與實際交易日的容許差（連假）
_ACTIVE_BOND_EXEMPT = date(2027, 1, 1)
_YEAR = 252


def _coverage(panel: Panel, names: set[str], start: date, end: date) -> list[str]:
    """用到的欄位從哪一天起才有資料。"""
    notes = []
    for name in sorted(names, key=list(FIELDS).index):
        if FIELDS[name].table == "daily":
            continue
        filled = np.flatnonzero(~np.isnan(panel.extra(name)).all(axis=1))
        title = FIELDS[name].title.split("（")[0]
        if not filled.size:
            notes.append(f"正本沒有「{title}」的資料，用到它的條件一律不成立。")
            continue
        first, last = panel.days[filled[0]], panel.days[filled[-1]]
        if first > start + _EDGE_SLACK:
            notes.append(f"「{title}」自 {first.isoformat()} 起才有資料，之前用到它的條件一律不成立。")
        if last < end - _EDGE_SLACK:
            notes.append(f"「{title}」只到 {last.isoformat()}，之後用到它的條件一律不成立。")
    return notes


def _adjustment(panel: Panel, start: date, end: date) -> list[str]:
    if panel.event_span is None:
        return ["正本沒有復權事件，報酬未含息，也未處理減資與分割。"]
    notes, (first, last) = [], panel.event_span
    if first > start + _COVERAGE_SLACK:
        notes.append(f"復權事件自 {first.isoformat()} 起才有，之前的除權息與減資沒有反映。")
    if last < end - _COVERAGE_SLACK:
        notes.append(f"復權事件只到 {last.isoformat()}，之後的除權息與減資沒有反映。")
    return notes


def limitations(
    panel: Panel,
    spec: Mapping[str, Any],
    catalog: StrategyCatalog,
    days: list[date],
    trades: np.ndarray,
    columns: np.ndarray,
    costs: list[dict],
    *,
    benchmark: np.ndarray | None,
    searched: bool = False,
) -> list[str]:
    """`searched`：最佳化的結果，樣本外驗證另外說明。"""
    start, end = days[0], days[-1]
    notes = [*_FIXED, *([] if searched else [_UNTESTED])]
    if spec["universe"]["block"] == "symbols":
        notes.append("標的由使用者事後挑選，含選股偏差與倖存者偏差，不能推論到其他股票。")
    if (trades["reason"] == DELISTED).any():
        notes.append("下市股以最後一個有價日的收盤價強制出場，實際可能拿不到這個價格。")

    if same_day := int((trades["exit_row"] == trades["entry_row"]).sum()):
        notes.append(f"有 {same_day} 筆在進場當天就出場，屬當沖；證交稅仍以一般稅率計，成本偏保守。")

    calls = [spec["universe"], spec["entry"], *spec["filters"], *spec["exits"], *([spec["ranking"]] if spec["ranking"] else [])]
    by_id = {block.id: block for block in catalog.blocks}
    used = {name for call in calls for name in by_id[call["block"]].fields}
    notes += _coverage(panel, used, start, end)
    notes += _adjustment(panel, start, end)

    traded = [columns[c] for c in np.unique(trades["col"])]
    if any(panel.categories[c] != "stock" for c in traded):
        notes.append("ETF 無法從現有資料分辨有沒有漲跌幅限制，不做異常跳動檢查。")
    dropped = sum(panel.excluded.get(panel.symbols[c], 0) for c in traded)
    if dropped:
        notes.append(f"買過的標的中，已排除 {dropped} 列興櫃時期的資料（議價成交，不是上市櫃價格）。")

    if benchmark is None:
        notes.append("TAIEX 報酬指數（含息）未涵蓋整段期間，基準從缺；不以未含息指數替代。")
    elif missing := int(np.isnan(benchmark).sum()):
        notes.append(f"TAIEX 報酬指數（含息）缺 {missing} 個交易日，缺日沿用前一日。")

    if spec["cost"].get("category_override"):
        notes.append(f"成本類別由使用者指定為 {spec['cost']['category_override']}，不依各檔類別計稅。")
    for cost in costs:
        if cost["status"] == "pending_legislation":
            notes.append(f"{cost['effective_from']} 起的 {cost['category']} 證交稅 {cost['sell_tax_rate']:.2%} 是假設，稅制尚未定案。")
    if end >= _ACTIVE_BOND_EXEMPT and any(panel.categories[c] == "etf" and panel.symbols[c].endswith("D") for c in traded):
        notes.append("主動式債券 ETF（尾碼 D）2027-01-01 起停徵證交稅，本結果仍以 0.1% 計，成本高估。")

    if len(days) < _YEAR:
        notes.append(f"期間不到一年（{len(days)} 個交易日），年化報酬與 Sharpe 不具參考意義。")
    if start - date.fromisoformat(spec["period"]["start"]) > _EDGE_SLACK:
        notes.append(f"資料自 {start.isoformat()} 起，晚於要求的起始日。")
    if date.fromisoformat(spec["period"]["end"]) - end > _EDGE_SLACK:
        notes.append(f"資料只到 {end.isoformat()}，早於要求的結束日。")
    return notes
