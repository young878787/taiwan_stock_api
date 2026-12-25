"""大盤基準：臺灣發行量加權股價報酬指數（TAIEX_TRI，含息）的日報酬。

讀正本 ``index_daily``（證交所 MFI94U，2008-01-02 起），不連網、不寫快取；
含息口徑與策略的復權價對齊。沒有含息指數時回 ``None``，由呼叫端改用等權基準，不以未含息的加權指數充數。
"""

from __future__ import annotations

import pandas as pd
import polars as pl

from kstock.config.settings import settings as kstock_settings
from kstock.storage.parquet import ParquetStore

TRI_LABEL = "臺灣大盤 TAIEX 報酬指數（含息）"
_INDEX_ID = "TAIEX_TRI"


def load_taiex_daily_returns(start: pd.Timestamp, end: pd.Timestamp) -> tuple[pd.Series, str] | None:
    """回傳 ([start, end] 內的大盤日報酬, 口徑標籤)；無資料時回 None。"""
    frame = (
        ParquetStore(settings_=kstock_settings)
        .read_normalized("index_daily", symbols=[_INDEX_ID])
        .filter(pl.col("close") > 0, pl.col("date").is_between(start.date(), end.date()))
        .sort("date")
    )
    close = pd.Series(frame["close"].to_numpy(), index=pd.to_datetime(frame["date"].to_list()), name="close")
    returns = close.pct_change().dropna()
    return None if returns.empty else (returns, TRI_LABEL)
