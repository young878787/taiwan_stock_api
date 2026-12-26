"""月營收 → 每日欄位（ADR 0018）：第 t 日看到的，是申報期限已過的最近一個月。

期限是次月 10 日，遇休市順延到下一個交易日，當日晚間才算可得；提早公告不提前使用，每日採集看到更晚才公告的就用
那一天。一個月的數字只用到下一個月的期限日為止：下個月還沒有資料時是缺值，不沿用舊值。
"""

from __future__ import annotations

from datetime import date

import numpy as np
import polars as pl

from kstock.models.schema import REVENUE_DUE_DAY

AMOUNTS = ("revenue_twd", "last_month_twd", "last_year_twd")
SCHEMA = {"symbol": pl.Utf8, "date": pl.Date, "first_seen": pl.Date, **dict.fromkeys(AMOUNTS, pl.Float64)}
_WINDOW = 3


def _due(index: int) -> date:
    """第 `index` 個月（年 × 12 ＋ 月 − 1）的營收，次月的申報期限（尚未順延）。"""
    year, month = divmod(index + 1, 12)
    return date(year, month + 1, REVENUE_DUE_DAY)


def _growth(now: np.ndarray, before: np.ndarray) -> np.ndarray:
    """比較基期 ≤ 0（含沒有上月數字時填的 0）沒有意義，回缺值。"""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(before > 0, now / before - 1.0, np.nan)


def _three_months(matrix: np.ndarray) -> np.ndarray:
    """含當月的近三個月合計；缺任何一個月為 NaN。"""
    out = np.full_like(matrix, np.nan)
    out[_WINDOW - 1 :] = sum(matrix[_WINDOW - 1 - back : matrix.shape[0] - back] for back in range(_WINDOW))
    return out


def daily_fields(frame: pl.DataFrame, rows: pl.Series, cols: pl.DataFrame, listed: np.ndarray) -> dict[str, np.ndarray]:
    """`rows` 是交易日，`cols` 是代碼與欄號 `_c`；回傳 [交易日, 標的] 的單精度矩陣。"""
    names = ("revenue", "revenue_yoy", "revenue_mom", "revenue_yoy_3m")
    out = {name: np.full(listed.shape, np.nan, dtype=np.float32, order="F") for name in names}
    placed = frame.join(cols, on="symbol", how="inner")
    if not placed.height:
        return out
    month = (placed["date"].dt.year().cast(pl.Int64) * 12 + placed["date"].dt.month() - 1).to_numpy()
    first, count = int(month.min()), int(month.max() - month.min()) + 1
    at = (month - first, placed["_c"].to_numpy())
    now, last_month, last_year = (np.full((count, listed.shape[1]), np.nan) for _ in AMOUNTS)
    for matrix, name in zip((now, last_month, last_year), AMOUNTS, strict=True):
        matrix[at] = placed[name].fill_null(np.nan).to_numpy()
    due = rows.search_sorted(pl.Series([_due(first + i) for i in range(count + 1)]), side="left").to_numpy().astype(np.int64)
    # 遲交：每日採集第一次看到的那天晚上才可得
    start = np.repeat(due[:count, None], listed.shape[1], axis=1)
    seen = placed.select(pl.col("first_seen").fill_null(date(1, 1, 1)))["first_seen"]
    start[at] = np.maximum(start[at], rows.search_sorted(seen, side="left").to_numpy())
    together = start.copy()
    for back in range(1, _WINDOW):
        together[back:] = np.maximum(together[back:], start[: count - back])

    values = {
        "revenue": (now, start),
        "revenue_yoy": (_growth(now, last_year), start),
        "revenue_mom": (_growth(now, last_month), start),
        "revenue_yoy_3m": (_growth(_three_months(now), _three_months(last_year)), together),
    }
    for name, (monthly, since) in values.items():
        for i in range(count):
            span = slice(int(due[i]), int(due[i + 1]))
            if span.start < span.stop:
                visible = np.arange(span.start, span.stop)[:, None] >= since[i][None, :]
                out[name][span] = np.where(visible, monthly[i][None, :], np.nan)
        out[name][~listed] = np.nan
    return out
