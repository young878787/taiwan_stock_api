"""入正本前的品質閘門（設計文件 §8）：以「市場×表」為單位，任一項不過 → 整批隔離、正本不動。

列數門檻：該市場前一個有官方來源資料的日期（往前 14 天內）列數 × 0.95
（法人 × 0.7：官方只列當日有法人買賣的證券，檔數隨交易起伏，2014-12-02 上櫃 430 → 375）；
沒有官方資料可比時（現況正本只有 FinMind 上市資料、沒有上櫃）用絕對下限。
下限依 A0 樣本實際檔數（裁切至宇宙後，2026-12：上市行情約 1,400、上櫃行情約 1,020、
上市法人約 1,350、上櫃法人約 890、上市融資券約 1,320、上櫃融資券約 930）保守訂定；
歷史日期檔數較少，回補（WP-A4）要自己傳 `floors`。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta

import polars as pl

from kstock.ingest.audit import Diff, diff_rows, id_column, read_between, write_audited
from kstock.ingest.job import JobContext
from kstock.obs import QualityGateFailed, get_logger, log_event
from kstock.storage.parquet import ParquetStore

FLOORS: Mapping[tuple[str, str], int] = {
    ("daily", "TSE"): 900,
    ("daily", "OTC"): 700,
    ("institutional", "TSE"): 900,
    ("institutional", "OTC"): 600,
    ("margin", "TSE"): 900,
    ("margin", "OTC"): 700,
}
RATIO = 0.95
TABLE_RATIOS: Mapping[str, float] = {"institutional": 0.7}  # 其餘表用 RATIO
_OFFICIAL_SOURCE = {"TSE": "twse", "OTC": "tpex"}
_LOOKBACK = timedelta(days=14)
_PRICES = ("open", "high", "low", "close")
# open 可能落在 [low, high] 外的來源（AGENTS.md「已知限制」：FinMind 興櫃／上櫃時期資料）
_RELAXED_OPEN_SOURCES = ("finmind",)

_log = get_logger("quality", "gate")


def _price_problems(frame: pl.DataFrame) -> list[tuple[str, pl.Expr]]:
    """回傳 (說明, 違規列條件)。四個價格全空是合法的（當日無整股成交）。"""
    open_, high, low, close = (pl.col(c) for c in _PRICES)
    nulls = pl.sum_horizontal(pl.col(c).is_null() for c in _PRICES)
    strict_open = ~pl.col("source").is_in(_RELAXED_OPEN_SOURCES)
    return [
        ("價格欄部分缺值", (nulls > 0) & (nulls < len(_PRICES))),
        ("收盤價不大於 0", close <= 0),
        ("最高、最低、收盤價關係不合", (low > high) | (close > high) | (close < low)),
        ("開盤價超出高低價", strict_open & ((open_ > high) | (open_ < low))),
    ]


def check_frame(table: str, frame: pl.DataFrame, day: date) -> list[str]:
    """欄值檢查；回傳問題清單（空 ＝ 通過）。"""
    key = id_column(table)
    rules: list[tuple[str, pl.Expr]] = [("日期與交易日不符", pl.col("date") != day)]
    if table == "daily":
        rules += _price_problems(frame)
        rules.append(("成交股數缺值或為負", pl.col("volume_shares").is_null() | (pl.col("volume_shares") < 0)))
        rules.append(("成交金額或筆數為負", (pl.col("turnover_twd") < 0) | (pl.col("trade_count") < 0)))
    elif table == "index_daily":
        low, high = pl.col("low"), pl.col("high")
        rules.append(("收盤指數缺值或不大於 0", pl.col("close").is_null() | (pl.col("close") <= 0)))
        rules.append(("指數開高低收關係不合", (low > high) | (pl.col("close") > high) | (pl.col("close") < low)))
    else:
        values = [c for c in frame.columns if c not in (key, "date", "source")]
        rules.append(("數值缺值或為負", pl.any_horizontal(pl.col(c).is_null() | (pl.col(c) < 0) for c in values)))
    problems = []
    for message, condition in rules:
        bad = frame.filter(condition.fill_null(False))
        if bad.height:
            problems.append(f"{message}：{bad.height} 列，如 {bad[key].head(3).to_list()}")
    if frame.select(key, "date").is_duplicated().any():
        problems.append("鍵重複")
    return problems


def baseline_rows(store: ParquetStore, table: str, market: str, day: date) -> int:
    """該市場前一個有官方資料的日期的列數；沒有 → 0。"""
    existing = read_between(store, table, day - _LOOKBACK, day - timedelta(days=1))
    official = existing.filter(pl.col("source") == _OFFICIAL_SOURCE[market])
    if official.height == 0:
        return 0
    return official.filter(pl.col("date") == official["date"].max()).height


def count_problems(
    table: str, market: str | None, rows: int, baseline: int,
    floors: Mapping[tuple[str, str], int] | None = None,
) -> list[str]:
    """列數檢查：`baseline` 是前一個有官方資料日期的列數（0 ＝ 沒有，改用下限）。"""
    if (table, market) not in FLOORS:
        return [] if rows else ["沒有任何列"]
    if baseline:
        ratio = TABLE_RATIOS.get(table, RATIO)
        if rows < baseline * ratio:
            return [f"列數 {rows} 低於前一交易日 {baseline} 的 {ratio} 倍"]
        return []
    floor = {**FLOORS, **(floors or {})}[(table, market)]
    return [] if rows >= floor else [f"列數 {rows} 低於下限 {floor}"]


def commit(
    ctx: JobContext, table: str, market: str | None, frame: pl.DataFrame,
    floors: Mapping[tuple[str, str], int] | None = None,
) -> Diff:
    """過閘門 → 寫正本並記 audit；不過 → 隔離並 raise `QualityGateFailed`。回傳寫入前的差異。"""
    problems = check_frame(table, frame, ctx.trade_date)
    baseline = baseline_rows(ctx.store, table, market, ctx.trade_date) if (table, market) in FLOORS else 0
    problems += count_problems(table, market, frame.height, baseline, floors)
    if problems:
        path = ctx.store.write_quarantine(table, frame, ctx.run_id)
        message = f"{table}／{market or '全部'} 未通過品質閘門：{'；'.join(problems)}"
        log_event(_log, "ERROR", "gate_failed", message, error_type="quality_gate", trade_date=ctx.trade_date,
                  rows=frame.height, table=table, market=market, problems=problems, quarantine=path)
        raise QualityGateFailed(message)
    diff = diff_rows(ctx.store, table, frame)
    write_audited(ctx, table, frame)
    return diff
