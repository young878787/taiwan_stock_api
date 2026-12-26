"""結果頁的限制事項：固定的口徑，加上這一次特有的資料限制。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

import numpy as np

from kstock.backtest.panel import Panel
from kstock.backtest.panel.fields import ATTRIBUTES, FIELDS
from kstock.backtest.sim.core import DELISTED
from kstock.backtest.sim.limits import unjudged
from kstock.userstate.backtests.catalog import StrategyCatalog

_FIXED = (
    "處置股、全額交割股沒有歷史名單，未建模；賣出款當天就用來買進（T+2 交割可抵沖，前提是券商同意）。",
    "股利以除息日再投入計，未扣股利所得稅與二代健保補充保費。",
)
_NO_LIMITS = "策略觸發就成交：未考慮漲跌停與單量能否成交，漲停追價與小型股的績效會高估；可以提高滑價做保守測試。"
_WITH_LIMITS = (
    "已模擬漲跌停：成交價在漲停就不買；在跌停就延到下一個成交時點再賣，停損也一樣。"
    "漲跌停價由前收與升降單位推算；開盤漲停、盤中打開的日子其實買得到，這裡一律當作買不到。",
    "未考慮單量能否成交，小型股的績效會高估；可以提高滑價做保守測試。",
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
        if FIELDS[name].table == "daily" or name in ATTRIBUTES:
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


def _revenue(panel: Panel, member: np.ndarray, columns: np.ndarray, days: list[date], first: int) -> list[str]:
    """用到月營收時的固定限制，以及逐年有多少檔沒有營收：缺的多是後來下市的公司，讀者要看得到偏差有多大。"""
    notes = [
        "月營收一律以法定申報期限（次月 10 日，遇休市順延）當日晚間可得計；歷史上的遲交無從得知，可能有少數提前使用。數字是更正後的最新值。",
        "月營收 2013-01 起改為合併口徑（IFRSs），和之前的金額不能直接相比；年增率用同一份報表的去年當月計算。",
    ]
    revenue = panel.extra("revenue")[first : first + len(days)][:, columns]
    if np.isnan(revenue).all():
        return notes
    inside = member & panel.listed[first : first + len(days)][:, columns] & panel.common[columns]
    years, found = np.array([day.year for day in days]), []
    for year in np.unique(years):
        rows = years == year
        stocks = inside[rows].any(axis=0)
        missing = stocks & ~(inside[rows] & ~np.isnan(revenue[rows])).any(axis=0)
        if missing.any():
            found.append(f"{year} 年 {int(missing.sum())}／{int(stocks.sum())} 檔（{missing.sum() / stocks.sum():.1%}）")
    if found:
        notes.append(
            "逐年統計，名單內的普通股在當年入選期間完全沒有營收資料、不會被營收條件選到的有：" + "、".join(found)
            + "。官方報表會拿掉後來下市的公司，缺的多屬此類，績效因此有倖存者偏差。"
        )
    return notes


def _fills(limits: tuple[np.ndarray, np.ndarray] | None, trades: np.ndarray) -> list[str]:
    """漲跌停怎麼處理；開啟模擬時列出有多少筆買賣判定不了。"""
    if limits is None:
        return [_NO_LIMITS]
    count = unjudged(limits, trades, DELISTED)
    skipped = f"有 {count} 筆買賣沒有判定漲跌停、照舊成交：ETF 等非普通股、上市前 5 日、前一個交易日沒有成交，或價格跳動查無原因的日子。"
    return [*_WITH_LIMITS, *([skipped] if count else [])]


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
    member: np.ndarray,
    first: int,
    benchmark: np.ndarray | None,
    limits: tuple[np.ndarray, np.ndarray] | None = None,
    searched: bool = False,
) -> list[str]:
    """`member`：逐日名單 [`days`, `columns`]，`first` 是第一天在面板的列號。`limits`：漲跌停價，沒有模擬時為 None。`searched`：最佳化的結果，樣本外驗證另外說明。"""
    start, end = days[0], days[-1]
    notes = [*_fills(limits, trades), *_FIXED, *([] if searched else [_UNTESTED])]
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
    if any(FIELDS[name].table == "monthly_revenue" for name in used):
        notes += _revenue(panel, member, columns, days, first)
    if "industry" in used:
        notes.append("產業是今天的分類，歷史期間有前視偏差：公司當時可能屬於別的產業，查無產業的（多為下市股）歸在「未分類」。")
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
