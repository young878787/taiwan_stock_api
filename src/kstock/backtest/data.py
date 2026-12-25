"""回測輸入：從正本讀單一標的的原始價與復權價、成本類別用的產業別、TAIEX 報酬指數。唯讀。

價格先過兩道規則（`kstock.quality.price_jumps`）：排除第一筆官方行情以前的列（興櫃時期，B8）；
普通股復權後仍超過漲跌幅上限的報酬以 0 計（B10），逐筆記在 `jumps`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl

from kstock.config.settings import Settings
from kstock.quality import price_jumps
from kstock.serving.adjust import backward_factors
from kstock.serving.category import classify
from kstock.storage.parquet import ParquetStore

BENCHMARK_ID = "TAIEX_TRI"
_READ_ATTEMPTS = 3


class BacktestInputError(ValueError):
    """資料或設定讓回測做不了；訊息可直接給使用者看。"""

    def __init__(self, message: str, error_type: str = "no_data") -> None:
        super().__init__(message)
        self.error_type = error_type


@dataclass(frozen=True)
class MarketData:
    # 有成交價的交易日（≤ end，含 start 以前供暖機），與其原始價、向後復權價
    dates: list[date]
    raw: list[float]
    adjusted: list[float]
    unpriced: list[date]  # 有列但沒有成交價（停牌、有量無價）
    in_instrument: bool
    industry: str | None
    event_coverage: tuple[date, date] | None  # 復權事件表（全部標的）的最早與最晚日
    symbol_events: list[date]
    benchmark: dict[date, float]
    data_version: str
    pre_listing: int = 0  # 排除的興櫃時期列數
    jumps: list[dict] = field(default_factory=list)  # 報酬以 0 計的跳動（price_jumps.JUMP_SCHEMA）


def _scan(store: ParquetStore, table: str, column: str, value: str, columns: list[str], schema: dict) -> pl.DataFrame:
    scans = [
        pl.scan_parquet(path, hive_partitioning=False).filter(pl.col(column) == value).select(columns)
        for path in store.normalized_files(table)
    ]
    if not scans:
        return pl.DataFrame(schema=schema)
    # 舊分割檔的全空欄是 Null 型別，需升型合併
    return pl.concat(pl.collect_all(scans), how="vertical_relaxed").cast(schema).sort("date")


def _neutralised(
    symbol: str, daily: pl.DataFrame, factors: pl.Series, sessions: pl.Series, contracts_dir: Path
) -> tuple[pl.Series, list[dict]]:
    """B10：把未解釋跳動的比例乘進復權因子；回傳（因子, 跳動清單）。`daily.close` 無成交為 null。"""
    rows = daily.select(pl.lit(symbol).alias("symbol"), "date", "close").with_columns(factors.alias("factor"))
    limits = price_jumps.load_price_limits(contracts_dir)
    jumps = price_jumps.find_jumps(rows, price_jumps.sessions_of(sessions), limits)
    if jumps.is_empty():
        return factors, []
    neutral = price_jumps.neutral_factors(jumps)
    steps = neutral["date"].search_sorted(rows["date"], side="right")
    table = pl.concat([pl.Series("neutral", [1.0]), neutral["neutral"]])
    return factors * table.gather(steps), jumps.to_dicts()


def _read(store: ParquetStore, symbol: str, end: date, version: str, contracts_dir: Path) -> MarketData:
    daily_schema = {"date": pl.Date, "close": pl.Float64, "source": pl.Utf8}
    recorded = _scan(store, "daily", "symbol", symbol, list(daily_schema), daily_schema)
    if recorded.is_empty():
        raise BacktestInputError(f"正本沒有 {symbol} 的日K資料")
    daily = price_jumps.listed_rows(recorded.with_columns(pl.lit(symbol).alias("symbol"))).select("date", "close")
    pre_listing = recorded.height - daily.height
    daily = daily.filter(pl.col("date") <= end)
    priced = (pl.col("close").is_finite() & (pl.col("close") > 0)).fill_null(False)
    daily = daily.with_columns(pl.when(priced).then(pl.col("close")).alias("close"))

    events = store.read_normalized("adj_event")
    coverage = (events["ex_date"].min(), events["ex_date"].max()) if events.height else None
    own = events.filter(pl.col("symbol") == symbol)

    index_schema = {"date": pl.Date, "close": pl.Float64}
    index = _scan(store, "index_daily", "index_id", BENCHMARK_ID, ["date", "close"], index_schema).filter(priced)

    instrument = store.read_normalized("instrument", symbols=[symbol])
    industry = instrument["industry"][0] if instrument.height else None

    factors, jumps = backward_factors(daily["date"], own), []
    if price_jumps.is_common_code(symbol) and classify(symbol, industry) == "stock":
        sessions = pl.concat([daily["date"], index["date"]])
        factors, jumps = _neutralised(symbol, daily, factors, sessions, contracts_dir)
    bars = daily.with_columns(factors.alias("factor")).filter(pl.col("close").is_not_null())
    return MarketData(
        dates=bars["date"].to_list(),
        raw=bars["close"].to_list(),
        adjusted=(bars["close"] * bars["factor"]).to_list(),
        unpriced=daily.filter(pl.col("close").is_null())["date"].to_list(),
        in_instrument=instrument.height > 0,
        industry=industry,
        event_coverage=coverage,
        symbol_events=sorted(own["ex_date"].to_list()),
        benchmark=dict(zip(index["date"].to_list(), index["close"].to_list(), strict=True)),
        data_version=version,
        pre_listing=pre_listing,
        jumps=jumps,
    )


def load_market(settings: Settings, symbol: str, end: date) -> MarketData:
    """讀取前後的資料版本不同（collector 正在寫）就重讀，確保 `data_version` 名實相符。"""
    store = ParquetStore(settings_=settings)
    for _ in range(_READ_ATTEMPTS):
        version = store.data_version()
        if version is None:
            raise BacktestInputError("尚無日K資料")
        try:
            market = _read(store, symbol, end, version, settings.contracts_dir)
        except FileNotFoundError:
            continue
        if store.data_version() == version:
            return market
    raise BacktestInputError("正本資料在回測期間持續更新中，請稍後重新送出")
