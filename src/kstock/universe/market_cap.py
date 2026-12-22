"""市值排名：快照日收盤（原始價）× 同一天的發行股數。

快照日＝`issued_shares` 上市與上櫃都有資料的日期。股數與股價一律同日（分割、減資前後混用
會錯數倍）；快照日無成交價時往前 30 個日曆日取最後收盤，並以 `price_date` 標示。
任一市場「快照日有行情列且有價格」的普通股比例低於 95% 時，該快照整個不用——
行情只回補了一部分的日期排出來的名單是錯的。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import polars as pl

from kstock.models.schema import TABLE_DTYPES
from kstock.obs import get_logger, log_event
from kstock.serving.category import classify
from kstock.storage.parquet import ParquetStore

MARKETS = ("TSE", "OTC")
MIN_COVERAGE = 0.95
PRICE_LOOKBACK = timedelta(days=30)

# 普通股＝4 碼數字且非 0 開頭（排除 ETF、ETN、特別股、受益證券）、非 91xx（存託憑證）
_COMMON_CODE = r"^[1-9]\d{3}$"
_TDR_PREFIX = "91"
# instrument 產業別中不屬於普通股者（ETF／ETN 另由 classify 判定）；查無產業別的代碼保留（下市股）
_NON_COMMON_INDUSTRIES = frozenset({"受益證券", "存託憑證", "大盤", "Index", "所有證券"})

_ITEM_COLUMNS = ["rank", "symbol", "name", "market", "industry", "close", "price_date",
                 "shares_issued", "market_cap_twd"]
_MEMBERSHIP_COLUMNS = ["snapshot_date", "rank", "symbol", "market", "close", "shares_issued",
                       "market_cap_twd"]

_log = get_logger("quality", "market_cap")


@dataclass(frozen=True)
class MarketCapRanking:
    as_of: date  # 實際採用的快照日
    requested: date | None
    market: str
    eligible_count: int  # 快照日該市場範圍內可排名（有價格）的普通股數
    items: pl.DataFrame
    skipped: tuple[date, ...] = ()  # as_of 之後、指定日（含）以前因行情覆蓋不足而不用的快照


class NoUsableSnapshot(LookupError):
    """沒有可用的市值快照。`first_available` 是全庫第一個可用快照（完全沒有時為 None）。"""

    def __init__(self, message: str, first_available: date | None = None) -> None:
        super().__init__(message)
        self.first_available = first_available


def rank_market_cap(store: ParquetStore, as_of: date | None = None, *, limit: int = 100,
                    market: str = "all") -> MarketCapRanking:
    """`as_of`（含）以前最近一個可用快照的市值前 `limit` 名；`as_of` 省略＝最新。"""
    if market != "all" and market not in MARKETS:
        raise ValueError(f"market 只能是 all、TSE、OTC：{market!r}")
    if limit < 1:
        raise ValueError(f"limit 至少 1：{limit}")
    shares = _common_shares(store)
    dates = _snapshot_dates(shares)
    found, skipped = _latest_usable(store, shares, [d for d in dates if as_of is None or d <= as_of])
    if found is None:
        later = [d for d in dates if as_of is not None and d > as_of]
        first = _priced(store, shares, later)[0]["date"].min() if later else None
        raise NoUsableSnapshot(_unusable_message(dates, as_of), first)
    snapshot = found["date"][0]
    scoped = found if market == "all" else found.filter(pl.col("market") == market)
    top = _ranked(scoped, limit)
    info = _instruments(store).select("symbol", "name", "industry")
    items = top.join(info, on="symbol", how="left", maintain_order="left").with_columns(
        pl.col("name").fill_null(pl.col("symbol")))
    return MarketCapRanking(snapshot, as_of, market, scoped.height, items.select(_ITEM_COLUMNS),
                            skipped)


def membership(store: ParquetStore, start: date, end: date, *, top_n: int = 100) -> pl.DataFrame:
    """[start, end] 內每個可用快照的市值前 `top_n` 名，另含 start 之前最近的一個可用快照。"""
    if start > end:
        raise ValueError(f"start 晚於 end：{start} > {end}")
    if top_n < 1:
        raise ValueError(f"top_n 至少 1：{top_n}")
    shares = _common_shares(store)
    dates = _snapshot_dates(shares)
    prior, skipped = _latest_usable(store, shares, [d for d in dates if d < start])
    inside = [d for d in dates if start <= d <= end]
    priced, unusable = _priced(store, shares, inside)
    skipped = (*skipped, *unusable)
    if skipped:
        log_event(_log, "WARNING", "market_cap_snapshot_skipped",
                  f"行情覆蓋不足 {MIN_COVERAGE:.0%}，略過快照："
                  + "、".join(d.isoformat() for d in sorted(skipped)), count=len(skipped))
    frames = [frame for frame in (prior, priced) if frame is not None and frame.height]
    if not frames:
        raise NoUsableSnapshot(_unusable_message(dates, end))
    ranked = _ranked(pl.concat(frames), top_n)
    return ranked.rename({"date": "snapshot_date"}).select(_MEMBERSHIP_COLUMNS)


def _unusable_message(dates: list[date], as_of: date | None) -> str:
    if not dates:
        return "沒有市值快照：issued_shares 尚無上市與上櫃同日的資料（kstock.backfill --official）"
    return (f"{(as_of or dates[-1]).isoformat()} 以前沒有可用的市值快照：快照日行情覆蓋不足 "
            f"{MIN_COVERAGE:.0%}，或指定日期早於第一個快照")


def _ranked(frame: pl.DataFrame, limit: int) -> pl.DataFrame:
    """每個快照日內市值由大到小、同值代碼升冪。"""
    ordered = frame.sort(["date", "market_cap_twd", "symbol"], descending=[False, True, False])
    ranked = ordered.with_columns((pl.int_range(pl.len()).over("date") + 1).cast(pl.Int64).alias("rank"))
    return ranked.filter(pl.col("rank") <= limit)


def _instruments(store: ParquetStore) -> pl.DataFrame:
    return store.read_normalized("instrument")


def _common_shares(store: ParquetStore) -> pl.DataFrame:
    """`issued_shares` 中的普通股列（symbol, market, date, shares_issued）。"""
    shares = store.read_normalized("issued_shares").select("symbol", "market", "date", "shares_issued")
    info = _instruments(store).select("symbol", "industry").drop_nulls()
    excluded = [s for s, industry in info.iter_rows()
                if industry in _NON_COMMON_INDUSTRIES or classify(s, industry) != "stock"]
    return shares.filter(
        pl.col("symbol").str.contains(_COMMON_CODE)
        & ~pl.col("symbol").str.starts_with(_TDR_PREFIX)
        & ~pl.col("symbol").is_in(excluded))


def _snapshot_dates(shares: pl.DataFrame) -> list[date]:
    both = shares.group_by("date").agg(pl.col("market").is_in(MARKETS).all().alias("known"),
                                       pl.col("market").n_unique().alias("markets"))
    return both.filter(pl.col("known") & (pl.col("markets") == len(MARKETS)))["date"].sort().to_list()


def _latest_usable(store: ParquetStore, shares: pl.DataFrame,
                   dates: list[date]) -> tuple[pl.DataFrame | None, tuple[date, ...]]:
    """`dates`（升冪）中最新的可用快照與比它新的不可用快照。先試最新一個，不行才整批讀。"""
    for batch in (dates[-1:], dates[:-1]):
        priced, unusable = _priced(store, shares, batch)
        if priced is not None and priced.height:
            latest = priced["date"].max()
            newer = tuple(d for d in dates if d > latest)
            return priced.filter(pl.col("date") == latest), newer
    return None, tuple(dates)


def _priced(store: ParquetStore, shares: pl.DataFrame,
            dates: list[date]) -> tuple[pl.DataFrame | None, tuple[date, ...]]:
    """指定快照日中可用者的已定價列（含 market_cap_twd），與覆蓋不足的日期。"""
    if not dates:
        return None, ()
    wanted = shares.filter(pl.col("date").is_in(dates))
    exact = _daily(store, dates[0], dates[-1], pl.col("date").is_in(dates))
    joined = wanted.join(exact.with_columns(pl.lit(True).alias("quoted")), on=["symbol", "date"],
                         how="left").with_columns(pl.col("quoted").fill_null(False))
    # 沒有行情列的比例已超標的日期不必再回頭找價（未回補行情的年份會有整批這種快照）
    usable = _covered(joined, pl.col("quoted"), dates)
    joined = joined.filter(pl.col("date").is_in(usable)).with_columns(
        pl.when(pl.col("close").is_not_null()).then(pl.col("date")).alias("price_date"))
    joined = _fill_from_earlier_days(store, joined)
    usable = _covered(joined, pl.col("quoted") & pl.col("close").is_not_null(), usable)
    priced = joined.filter(pl.col("date").is_in(usable) & pl.col("close").is_not_null())
    priced = priced.with_columns((pl.col("close") * pl.col("shares_issued")).alias("market_cap_twd"))
    return priced.drop("quoted"), tuple(d for d in dates if d not in set(usable))


def _covered(frame: pl.DataFrame, has_price: pl.Expr, dates: list[date]) -> list[date]:
    """兩市場的覆蓋率都達標的日期。"""
    ratios = frame.group_by("date", "market").agg(has_price.mean().alias("ratio"))
    passed = ratios.group_by("date").agg((pl.col("ratio") >= MIN_COVERAGE).all().alias("ok"))
    good = set(passed.filter(pl.col("ok"))["date"].to_list())
    return [d for d in dates if d in good]


def _fill_from_earlier_days(store: ParquetStore, frame: pl.DataFrame) -> pl.DataFrame:
    """快照日無成交價者，取之前 30 個日曆日內最後一個收盤。"""
    missing = frame.filter(pl.col("close").is_null())
    if missing.is_empty():
        return frame
    first, last = missing["date"].min(), missing["date"].max()
    symbols = missing["symbol"].unique().to_list()
    history = _daily(store, first - PRICE_LOOKBACK, last, pl.col("symbol").is_in(symbols))
    history = history.drop_nulls("close").rename({"date": "price_date"}).sort("price_date")
    filled = missing.drop("close", "price_date").sort("date").join_asof(
        history, left_on="date", right_on="price_date", by="symbol", strategy="backward",
        tolerance=PRICE_LOOKBACK, check_sortedness=False)
    return pl.concat([frame.filter(pl.col("close").is_not_null()), filled.select(frame.columns)])


def _daily(store: ParquetStore, start: date, end: date, predicate: pl.Expr) -> pl.DataFrame:
    """只讀涵蓋年度的 daily 分割檔與三個欄位；非正收盤視為無成交價。"""
    schema = {c: TABLE_DTYPES["daily"][c] for c in ("symbol", "date", "close")}
    scans = [
        pl.scan_parquet(path, hive_partitioning=False)
        .select(pl.col(name).cast(dtype) for name, dtype in schema.items())
        .filter(pl.col("date").is_between(start, end) & predicate)
        for path in store.normalized_files("daily")
        if start.year <= int(path.parent.name.removeprefix("year=")) <= end.year
    ]
    if not scans:
        return pl.DataFrame(schema=schema)
    return pl.concat(scans).with_columns(
        pl.when(pl.col("close") > 0).then(pl.col("close")).alias("close")).collect()
