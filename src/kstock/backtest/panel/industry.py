"""每檔的產業名稱（`data.industry`）：現行分類，不是當時的分類，用在歷史期間有前視偏差。

正本 `instrument` 混有新舊來源的寫法（「金融保險」「金融保險業」），同一個產業要合併才能互相比較；
查無產業的（多為下市股）用月營收報表上最近一次列的產業補，仍沒有就歸「未分類」，不猜。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import polars as pl

UNKNOWN = "未分類"
SCHEMA = {"symbol": pl.Utf8, "date": pl.Date, "industry": pl.Utf8}
# 只合併同一個產業的不同寫法。「電子工業」「化學生技醫療」是已拆分的舊大類，對不到現在的哪一類，保留原名
_SAME = {
    "其他": "其他業",
    "其他電子類": "其他電子業",
    "建材營造": "建材營造業",
    "貿易百貨": "貿易百貨業",
    "農業科技": "農業科技業",
    "運動休閒類": "運動休閒",
    "觀光事業": "觀光餐旅",
    "金融業": "金融保險業",
    "金融保險": "金融保險業",
    "上櫃ETF": "ETF",
    "上櫃指數股票型基金(ETF)": "ETF",
    "指數投資證券(ETN)": "ETN",
}
_NOT_INDUSTRY = ("", "管理股票", "所有證券")  # 交易方式或證券種類，不是產業


def name_of(industry: str | None) -> str | None:
    """正本的寫法 → 合併後的名稱；沒有產業時為 None。"""
    if industry is None or industry in _NOT_INDUSTRY:
        return None
    return _SAME.get(industry, industry)


def industries(symbols: Sequence[str], listed: Mapping[str, str | None], revenue: pl.DataFrame) -> list[str]:
    """`listed`：`instrument` 的產業；`revenue`：月營收各列（symbol、date、industry）。"""
    known = revenue.filter(pl.col("industry").is_not_null() & ~pl.col("industry").is_in(_NOT_INDUSTRY))
    latest = dict(known.sort("date").group_by("symbol", maintain_order=True).last().select("symbol", "industry").iter_rows())
    return [name_of(listed.get(symbol)) or name_of(latest.get(symbol)) or UNKNOWN for symbol in symbols]
