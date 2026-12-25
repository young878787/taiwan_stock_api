"""復權因子（設計文件 D3、D7）：正本只存原始價，因子由 `adj_event` 即時計算。

單一事件的比例 `r = ref_price / prev_close`：

- 前復權（畫面切換，最新價＝真實價）：`adj_t = raw_t × Π_{ex_date > t} r`
- 向後復權（回測報酬，最早價＝真實價）：`adj_t = raw_t × Π_{ex_date ≤ t} 1/r`

開高低收同乘一個因子，成交量不調整。`events` 是單一標的的 `adj_event` 列
（用到 `ex_date`、`prev_close`、`ref_price`）；同日重複、價格非正數或缺值一律 raise ValueError。
ex_date 晚於最後一根 K 棒的事件照樣計入前復權因子（與參考實作一致），是否傳入由呼叫端決定。

黃金樣本：`contracts/fixtures/adjust/`。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

_PRICES = ("open", "high", "low", "close")


def _ratios(events: pl.DataFrame) -> tuple[pl.Series, pl.Series]:
    """驗證事件，回傳依 ex_date 升冪排列的 (ex_date, 比例)。"""
    if "symbol" in events.columns and events["symbol"].n_unique() > 1:
        raise ValueError("復權事件只能屬於同一標的")
    ordered = events.select(
        pl.col("ex_date").cast(pl.Date), pl.col("prev_close", "ref_price").cast(pl.Float64)
    ).sort("ex_date")
    if ordered["ex_date"].null_count():
        raise ValueError("復權事件的 ex_date 不得為空值")
    if ordered["ex_date"].is_duplicated().any():
        raise ValueError("同一標的同一 ex_date 只能有一筆事件（合併現金與股票股利後的參考價）")
    for name in ("prev_close", "ref_price"):
        price = ordered[name]
        if price.null_count() or not (price.is_finite() & (price > 0)).all():
            raise ValueError(f"復權事件的 {name} 必須是正數")
    return ordered["ex_date"], (ordered["ref_price"] / ordered["prev_close"])


def _bar_dates(dates: pl.Series | Sequence[date]) -> pl.Series:
    series = dates.cast(pl.Date) if isinstance(dates, pl.Series) else pl.Series(dates, dtype=pl.Date)
    if series.null_count():
        raise ValueError("K 棒日期不得為空值")
    return series


def _factors(dates: pl.Series | Sequence[date], events: pl.DataFrame, mode: str) -> pl.Series:
    """累乘表＋二分搜尋：`table[k]` 是「已有 k 個事件生效」時的因子。"""
    ex_dates, ratios = _ratios(events)
    one = pl.Series([1.0])
    if mode == "forward":
        table = pl.concat([ratios.cum_prod(reverse=True), one])
    elif mode == "backward":
        table = pl.concat([one, (1.0 / ratios).cum_prod()])
    else:
        raise ValueError(f"未知復權模式：{mode}")
    effective = ex_dates.search_sorted(_bar_dates(dates), side="right")
    return table.gather(effective).alias("factor")


def forward_factors(dates: pl.Series | Sequence[date], events: pl.DataFrame) -> pl.Series:
    return _factors(dates, events, "forward")


def backward_factors(dates: pl.Series | Sequence[date], events: pl.DataFrame) -> pl.Series:
    return _factors(dates, events, "backward")


def backward_factor_frame(rows: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """多檔一起算：`rows`（symbol、date，其他欄位原樣保留）附上向後復權因子 `factor`，列序不變。

    與逐檔呼叫 `backward_factors` 同義（累乘順序也相同，測試逐位元比對）；事件的檢查規則一樣。
    """
    checked = [_ratios(own) for own in events.partition_by("symbol")]
    symbols = [own["symbol"][0] for own in events.partition_by("symbol")]
    parts = [
        pl.DataFrame({"date": days, "factor": (1.0 / ratios).cum_prod()}).with_columns(pl.lit(symbol).alias("symbol"))
        for symbol, (days, ratios) in zip(symbols, checked, strict=True)
    ]
    if not parts:
        return rows.with_columns(pl.lit(1.0).alias("factor"))
    table = pl.concat(parts).sort("date")
    indexed = rows.with_row_index("_order").sort("date")
    joined = indexed.join_asof(table, on="date", by="symbol", strategy="backward", check_sortedness=False)
    return joined.sort("_order").drop("_order").with_columns(pl.col("factor").fill_null(1.0))


def adjust_bars(df: pl.DataFrame, events: pl.DataFrame, mode: str) -> pl.DataFrame:
    """單一標的的日 K → 開高低收乘上因子並附 `factor` 欄；`mode` 為 forward 或 backward。

    缺值價格維持缺值；其他欄位原樣保留。
    """
    symbols: set[str] = set()
    for frame in (df, events):
        if "symbol" in frame.columns:
            symbols.update(frame["symbol"].unique().to_list())
    if len(symbols) > 1:
        raise ValueError(f"K 棒與復權事件必須是同一標的：{sorted(symbols)[:5]}")
    factor = _factors(df["date"], events, mode)
    return df.with_columns(factor).with_columns([pl.col(name) * pl.col("factor") for name in _PRICES])


def anchor_to_forward(time: date | str, price_raw: float, events: pl.DataFrame) -> float:
    """線條錨點（原始價，D7）→ 前復權畫面上的價格；錨點日期不必是 K 棒日。"""
    day = date.fromisoformat(time) if isinstance(time, str) else time
    return price_raw * forward_factors([day], events).item()
