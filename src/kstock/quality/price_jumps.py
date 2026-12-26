"""價格品質規則（回測邊界契約 B8、B10）：排除興櫃時期的列、找出未解釋的價格跳動。

- **B8**：早於該檔第一筆官方行情的列是興櫃議價成交，沒有漲跌幅限制，開盤價也常落在高低價之外，一律排除。
- **B10**：復權後的報酬仍超過漲跌幅上限，而且不是新上市前 5 日 → 該日報酬以 0 計。
  有掛牌、沒成交的日子漲跌基準照樣會移動，容許幅度依掛牌日數複合；否則會把連續跌停的真實虧損歸零。
- 連續缺席超過 `RELISTED_AFTER` 個交易日視為另一檔證券（代碼重用或長期停牌後重新掛牌），前後不相接。

歸零的做法是在復權因子上乘一個修正比例，讓訊號、報酬與損益用同一份價格。
只適用普通股：ETF 可能含國外成分而沒有漲跌幅限制，從現有資料分辨不出來（B5）。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import polars as pl

COMMON_CODE = r"^[1-9]\d{3}$"  # 91xx 為存託憑證，另行排除
RELISTED_AFTER = 250
OFFICIAL = pl.col("source").str.starts_with("twse") | pl.col("source").str.starts_with("tpex")

JUMP_SCHEMA = {
    "symbol": pl.Utf8,
    "date": pl.Date,
    "prev_date": pl.Date,
    "prev_close": pl.Float64,
    "close": pl.Float64,
    "return": pl.Float64,  # 歸零前的復權報酬
    "reason": pl.Utf8,  # limit／relisted
}


Steps = tuple[tuple[float, float], ...]  # （價格上限, 檔位），由低到高；最後一檔的上限為無限大


@dataclass(frozen=True)
class PriceLimits:
    entries: tuple[tuple[date, float], ...]  # （生效日, 幅度），升冪
    tolerance: float
    no_limit_days: int
    ticks: tuple[tuple[date, Steps], ...]  # （生效日, 升降單位），升冪

    def rate(self, day: pl.Expr) -> pl.Expr:
        value = pl.lit(self.entries[0][1])
        for since, limit in self.entries[1:]:
            value = pl.when(day >= since).then(limit).otherwise(value)
        return value

    def regimes(self, days: list[date]) -> list[tuple[int, int, float, Steps]]:
        """交易日軸切成幅度與檔位都不變的區段：（起列, 迄列（不含）, 幅度, 升降單位）。早於第一筆的用第一筆。"""

        def in_force(table: tuple, day: date) -> Any:
            return next((value for since, value in reversed(table) if since <= day), table[0][1])

        changes = {since for since, _ in (*self.entries, *self.ticks)}
        starts = sorted({0, *(next((i for i, day in enumerate(days) if day >= since), len(days)) for since in changes)} - {len(days)})
        return [
            (first, stop, in_force(self.entries, days[first]), in_force(self.ticks, days[first]))
            for first, stop in zip(starts, [*starts[1:], len(days)], strict=True)
        ]


@lru_cache(maxsize=4)
def load_price_limits(contracts_dir: Path) -> PriceLimits:
    document = json.loads((contracts_dir / "price_limits.json").read_text(encoding="utf-8"))
    entries = sorted((date.fromisoformat(e["effective_from"]), float(e["limit"])) for e in document["entries"])
    ticks = sorted(
        (date.fromisoformat(e["effective_from"]), tuple((math.inf if s["below"] is None else float(s["below"]), float(s["tick"])) for s in e["steps"]))
        for e in document["ticks"]
    )
    return PriceLimits(tuple(entries), float(document["tolerance"]), int(document["new_listing"]["no_limit_days"]), tuple(ticks))


def is_common(symbol: pl.Expr) -> pl.Expr:
    return symbol.str.contains(COMMON_CODE) & ~symbol.str.starts_with("91")


def is_common_code(symbol: str) -> bool:
    return pl.select(is_common(pl.lit(symbol))).item()


def listed_rows(daily: pl.DataFrame) -> pl.DataFrame:
    """B8：去掉早於第一筆官方行情的列。沒有任何官方行情的標的（測試資料、其他來源）原樣保留。"""
    first = daily.filter(OFFICIAL).group_by("symbol").agg(pl.col("date").min().alias("_first"))
    joined = daily.join(first, on="symbol", how="left", maintain_order="left")
    return joined.filter(pl.col("_first").is_null() | (pl.col("date") >= pl.col("_first"))).drop("_first")


def sessions_of(days: pl.Series) -> pl.DataFrame:
    """交易日軸：（date, session），session 從 0 起。"""
    return pl.DataFrame({"date": days.unique().sort()}).with_columns(pl.int_range(pl.len()).alias("session"))


def price_gaps(rows: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """每個有成交價的列，附上與前一個成交價之間的掛牌日數、缺席日數與掛牌後第幾個成交日。

    `rows`：symbol、date、close（無成交為 null）、factor（向後復權因子）。
    """
    ordered = rows.join(sessions, on="date", how="inner").sort("symbol", "session")
    ordered = ordered.with_columns(
        pl.int_range(pl.len()).over("symbol").alias("_row"),
        (pl.col("session") - pl.col("session").shift(1) - 1).over("symbol").fill_null(0).alias("_absent"),
    )
    # 缺席要累計在有掛牌的列之間，中間可能夾著沒成交的列
    ordered = ordered.with_columns(
        (pl.col("_absent") > RELISTED_AFTER).cum_sum().over("symbol").alias("segment"),
        pl.col("_absent").cum_sum().over("symbol").alias("_absent_total"),
    )
    priced = ordered.filter(pl.col("close").is_not_null())
    return priced.with_columns(
        (pl.col("close") * pl.col("factor")).alias("adjusted"),
        (pl.col("_row") - pl.col("_row").shift(1)).over("symbol").alias("listed_days"),
        (pl.col("_absent_total") - pl.col("_absent_total").shift(1)).over("symbol").alias("absent_days"),
        pl.int_range(pl.len()).over("symbol", "segment").alias("nth"),
        pl.col("segment").shift(1).over("symbol").alias("_prev_segment"),
        pl.col("date").shift(1).over("symbol").alias("prev_date"),
        pl.col("close").shift(1).over("symbol").alias("prev_close"),
    ).with_columns((pl.col("adjusted") / pl.col("adjusted").shift(1).over("symbol") - 1.0).alias("return"))


def find_jumps(rows: pl.DataFrame, sessions: pl.DataFrame, limits: PriceLimits) -> pl.DataFrame:
    """未解釋的價格跳動（欄位見 `JUMP_SCHEMA`）。只應傳入普通股；欄位需求同 `price_gaps`。"""
    if rows.is_empty():
        return pl.DataFrame(schema=JUMP_SCHEMA)
    gaps = price_gaps(rows, sessions).filter(pl.col("prev_date").is_not_null())
    first_day = sessions["date"][0]
    starts = rows.group_by("symbol").agg(pl.col("date").min().alias("_start"))
    gaps = gaps.join(starts, on="symbol", how="left", maintain_order="left")
    rate, days = limits.rate(pl.col("date")), pl.col("listed_days")
    upper = (1.0 + rate).pow(days) - 1.0 + limits.tolerance
    lower = (1.0 - rate).pow(days) - 1.0 - limits.tolerance
    # 資料起點就在場的標的不是新上市；重新掛牌的那一段算新上市
    fresh = (pl.col("nth") < limits.no_limit_days) & ((pl.col("segment") > 0) | (pl.col("_start") > first_day))
    relisted = pl.col("segment") != pl.col("_prev_segment")
    beyond = ~fresh & ((pl.col("return") > upper) | (pl.col("return") < lower))
    return (
        gaps.filter(relisted | beyond)
        .with_columns(pl.when(relisted).then(pl.lit("relisted")).otherwise(pl.lit("limit")).alias("reason"))
        .select(list(JUMP_SCHEMA))
        .sort("symbol", "date")
    )


def describe(jump: dict) -> str:
    """一筆跳動 → 給使用者看的一句話。"""
    why = "長期停牌或代碼重用後重新掛牌" if jump["reason"] == "relisted" else "超過漲跌幅上限且查無除權息、減資或分割事件"
    return (
        f"{jump['symbol']} {jump['date'].isoformat()} 收盤 {jump['close']:g}（前一成交價 {jump['prev_date'].isoformat()}"
        f" {jump['prev_close']:g}，復權後 {jump['return']:+.1%}）：{why}，該日報酬以 0 計。"
    )


def neutral_factors(jumps: pl.DataFrame) -> pl.DataFrame:
    """每筆跳動 → 自該日起要乘上的累計修正比例（symbol, date, neutral）；乘上後該日報酬為 0。"""
    return jumps.sort("symbol", "date").select(
        "symbol", "date", (1.0 / (1.0 + pl.col("return"))).cum_prod().over("symbol").alias("neutral")
    )
