"""最後交易日行情的參考實作（計畫 §1.5；樣本見 contracts/fixtures/quotes/）。

輸入為單一標的依日期嚴格遞增的原始價日K（欄式）與除權息事件。規則：

- date＝最後一列的日期（停牌、下市股即它自己的最後日期）；close、volume_shares 取該列，缺值為 null。
- base＝前一個有收盤價的交易日收盤；上次收盤之後（含停牌期間）到 date 有除權息時，改用其中最後一個事件的參考價，
  並標 ex_dividend。沒有前一個收盤（首日上市）時為 null。
- change＝close − base（四捨五入到小數 4 位）、change_pct＝change ÷ base × 100；任一為 null 時皆為 null。
- avg_volume_30d_shares＝date 之前 30 列成交量的平均，**不含當日**（當日量除以它才是量比）；
  不足 30 列或其中有缺值時為 null。成交量 0 照樣計入。
- provisional＝date 等於 provisional_volume_date（當日量還會變）。

正式程式不得 import 本模組（rule: contract-tools-not-imported）。
"""

from __future__ import annotations

from math import floor

AVERAGE_ROWS = 30


def quote(columns: dict[str, list], events: list[dict], provisional_volume_date: str | None = None) -> dict:
    days, closes, volumes = columns["date"], columns["close"], columns["volume_shares"]
    if not days or any(a >= b for a, b in zip(days, days[1:])):
        raise ValueError("至少一列，且日期必須嚴格遞增")
    day, close = days[-1], closes[-1]
    earlier = [i for i in range(len(days) - 1) if closes[i] is not None]
    base, ex_dividend = None, False
    if earlier:
        base = closes[earlier[-1]]
        since = days[earlier[-1]]
        crossed = sorted((e for e in events if since < e["ex_date"] <= day), key=lambda e: e["ex_date"])
        if crossed:
            base, ex_dividend = crossed[-1]["ref_price"], True
    change = None if close is None or base is None else floor((close - base) * 10_000 + 0.5) / 10_000
    window = volumes[:-1][-AVERAGE_ROWS:]
    known = len(window) == AVERAGE_ROWS and all(v is not None for v in window)
    return {
        "date": day,
        "close": close,
        "base": base,
        "change": change,
        "change_pct": None if change is None else change / base * 100,
        "volume_shares": volumes[-1],
        "avg_volume_30d_shares": sum(window) / AVERAGE_ROWS if known else None,
        "ex_dividend": ex_dividend,
        "provisional": day == provisional_volume_date,
    }
