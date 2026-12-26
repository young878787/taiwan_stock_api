"""月營收：年增率的過濾與排名。申報期限（次月 10 日，遇休市順延）當日晚間可得，最早次日成交。"""

from __future__ import annotations

from kstock.backtest.blocks.base import Choice, Float, block

_BASIS = Choice(
    "three_months", "比較期間", {"three_months": "近 3 個月合計", "one_month": "單月"},
    description="近 3 個月合計可減少農曆年落在不同月份的影響。",
)
_FIELDS = {"three_months": "revenue_yoy_3m", "one_month": "revenue_yoy"}


@block(
    id="revenue_growth", kind="filter", title="營收年增率達標",
    description="最近一次已過申報期限的月營收，比去年同期成長達到門檻；沒有營收資料的股票不成立。",
    fields=tuple(_FIELDS.values()),
    params={"min_growth": Float(-1, 10, 0.2, "最低年增率", step=0.05, unit="percent"), "basis": _BASIS},
)
def revenue_growth(data, p):
    return data[_FIELDS[p["basis"]]] >= p["min_growth"]


@block(
    id="revenue_yoy_rank", kind="ranking", title="營收年增率",
    description="最近一次已過申報期限的月營收年增率；沒有營收資料的股票不參與排名。",
    fields=tuple(_FIELDS.values()), params={"basis": _BASIS},
)
def revenue_yoy_rank(data, p):
    return data[_FIELDS[p["basis"]]]
