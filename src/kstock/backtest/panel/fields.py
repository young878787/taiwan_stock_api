"""策略可用的資料欄位，以及「何時可得」（計畫書 2.2）：決定最早能在哪個時點成交。

發布時間以 `contracts/jobs.json` 為準：法人 16:30、最終成交量 18:00、融資融券 21:30；
月營收一律以申報期限（次月 10 日，遇休市順延）當日晚間計，提早公告不提前使用（ADR 0018）。
盤後定價在 14:30 撮合，所以只有價格與市值能用在當日成交。
"""

from __future__ import annotations

from dataclasses import dataclass

PRIOR, CLOSE, EVENING = "prior", "close", "evening"
_ORDER = (PRIOR, CLOSE, EVENING)

# 成交時點 → 能用哪些可得時點的欄位
EXECUTIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "next_open": ("次日開盤", _ORDER),
    "next_close": ("次日收盤", _ORDER),
    "same_close": ("當日盤後定價（只限價格與市值）", (PRIOR, CLOSE)),
}


@dataclass(frozen=True)
class FieldDef:
    title: str
    available: str
    available_text: str
    table: str
    how: str  # 週、月彙總方式：first／max／min／last（最後一個有值的日子）／end（期末那一天，缺值就是缺值）／sum


_CLOSE_TEXT, _VOLUME_TEXT = "當日收盤", "當日 18:00（含盤後定價的最終值）"
_CHIPS_TEXT, _MARGIN_TEXT = "當日 16:30", "當日 21:30"
_REVENUE_TEXT = "次月 10 日（遇休市順延）晚間；遲交者為首次看到當日"

FIELDS: dict[str, FieldDef] = {
    "open": FieldDef("開盤價（含息復權）", CLOSE, _CLOSE_TEXT, "daily", "first"),
    "high": FieldDef("最高價（含息復權）", CLOSE, _CLOSE_TEXT, "daily", "max"),
    "low": FieldDef("最低價（含息復權）", CLOSE, _CLOSE_TEXT, "daily", "min"),
    "close": FieldDef("收盤價（含息復權）", CLOSE, _CLOSE_TEXT, "daily", "last"),
    "volume": FieldDef("成交股數（分割、減資前後換算成同一基準）", EVENING, _VOLUME_TEXT, "daily", "sum"),
    "turnover": FieldDef("成交金額（元）", EVENING, _VOLUME_TEXT, "daily", "sum"),
    "foreign_net": FieldDef("外資買賣超股數（同一基準）", EVENING, _CHIPS_TEXT, "institutional", "sum"),
    "trust_net": FieldDef("投信買賣超股數（同一基準）", EVENING, _CHIPS_TEXT, "institutional", "sum"),
    "dealer_net": FieldDef("自營商買賣超股數（同一基準）", EVENING, _CHIPS_TEXT, "institutional", "sum"),
    "margin_balance": FieldDef("融資餘額股數（同一基準）", EVENING, _MARGIN_TEXT, "margin", "last"),
    "short_balance": FieldDef("融券餘額股數（同一基準）", EVENING, _MARGIN_TEXT, "margin", "last"),
    "market_cap": FieldDef("市值（元）", PRIOR, "早於當日的最近一次快照", "issued_shares", "last"),
    "market_cap_rank": FieldDef("市值名次", PRIOR, "早於當日的最近一次快照", "issued_shares", "last"),
    "revenue": FieldDef("最近一個月的營收（元）", EVENING, _REVENUE_TEXT, "monthly_revenue", "end"),
    "revenue_yoy": FieldDef("單月營收年增率（0.2 為成長 20%）", EVENING, _REVENUE_TEXT, "monthly_revenue", "end"),
    "revenue_mom": FieldDef("單月營收月增率", EVENING, _REVENUE_TEXT, "monthly_revenue", "end"),
    "revenue_yoy_3m": FieldDef("近 3 個月合計營收年增率", EVENING, _REVENUE_TEXT, "monthly_revenue", "end"),
    "market": FieldDef("大盤：TAIEX 含息報酬指數收盤，每一欄相同", CLOSE, _CLOSE_TEXT, "index_daily", "end"),
    "industry": FieldDef("每檔一個產業名稱（現行分類，非當時分類）", PRIOR, "隨時，但歷史期間有前視偏差", "instrument", "end"),
}

ATTRIBUTES = ("market", "industry")  # 策略寫 data.market、data.industry；不是「日期 × 股票」的面板欄位，積木不能用
PRICES = ("open", "high", "low", "close")


def latest(available: list[str]) -> str:
    """多個欄位一起用時，最晚可得的那一個決定時點。"""
    return max(available, key=_ORDER.index, default=PRIOR)
