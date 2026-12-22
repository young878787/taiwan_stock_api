"""回測輸入：從正本讀單一標的的原始價與復權價、成本類別用的產業別、TAIEX 報酬指數。唯讀。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import polars as pl

from kstock.config.settings import Settings
from kstock.serving.adjust import backward_factors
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


def _scan(store: ParquetStore, table: str, column: str, value: str, columns: list[str], schema: dict) -> pl.DataFrame:
    scans = [
        pl.scan_parquet(path, hive_partitioning=False).filter(pl.col(column) == value).select(columns)
        for path in store.normalized_files(table)
    ]
    if not scans:
        return pl.DataFrame(schema=schema)
    # 舊分割檔的全空欄是 Null 型別，需升型合併
    return pl.concat(pl.collect_all(scans), how="vertical_relaxed").cast(schema).sort("date")


def _read(store: ParquetStore, symbol: str, end: date, version: str) -> MarketData:
    daily = _scan(store, "daily", "symbol", symbol, ["date", "close"], {"date": pl.Date, "close": pl.Float64})
    if daily.is_empty():
        raise BacktestInputError(f"正本沒有 {symbol} 的日K資料")
    daily = daily.filter(pl.col("date") <= end)
    priced = (pl.col("close").is_finite() & (pl.col("close") > 0)).fill_null(False)
    bars = daily.filter(priced)

    events = store.read_normalized("adj_event")
    coverage = (events["ex_date"].min(), events["ex_date"].max()) if events.height else None
    own = events.filter(pl.col("symbol") == symbol)
    factors = backward_factors(bars["date"], own)

    index_schema = {"date": pl.Date, "close": pl.Float64}
    index = _scan(store, "index_daily", "index_id", BENCHMARK_ID, ["date", "close"], index_schema).filter(priced)

    instrument = store.read_normalized("instrument", symbols=[symbol])
    return MarketData(
        dates=bars["date"].to_list(),
        raw=bars["close"].to_list(),
        adjusted=(bars["close"] * factors).to_list(),
        unpriced=daily.filter(~priced)["date"].to_list(),
        in_instrument=instrument.height > 0,
        industry=instrument["industry"][0] if instrument.height else None,
        event_coverage=coverage,
        symbol_events=sorted(own["ex_date"].to_list()),
        benchmark=dict(zip(index["date"].to_list(), index["close"].to_list(), strict=True)),
        data_version=version,
    )


def load_market(settings: Settings, symbol: str, end: date) -> MarketData:
    """讀取前後的資料版本不同（collector 正在寫）就重讀，確保 `data_version` 名實相符。"""
    store = ParquetStore(settings_=settings)
    for _ in range(_READ_ATTEMPTS):
        version = store.data_version()
        if version is None:
            raise BacktestInputError("尚無日K資料")
        try:
            market = _read(store, symbol, end, version)
        except FileNotFoundError:
            continue
        if store.data_version() == version:
            return market
    raise BacktestInputError("正本資料在回測期間持續更新中，請稍後重新送出")
