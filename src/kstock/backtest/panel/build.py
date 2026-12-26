"""從正本建面板：逐年讀取後直接填進矩陣，不把整張表讀進記憶體。

價格規則與網頁其他地方同一份實作：興櫃列與未解釋的跳動見 `kstock.quality.price_jumps`（B8、B10），
復權因子的算法同 `kstock.serving.adjust`（累乘順序相同，結果逐位元一致）。
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date

import numpy as np
import polars as pl

from kstock.backtest.panel import industry, revenue
from kstock.backtest.panel.fields import ATTRIBUTES, FIELDS, PRICES
from kstock.backtest.panel.model import FloatMatrix, Panel
from kstock.config.settings import Settings
from kstock.quality import price_jumps
from kstock.serving.category import classify
from kstock.storage.parquet import ParquetStore
from kstock.universe.market_cap import NoUsableSnapshot, membership

BENCHMARK_ID = "TAIEX_TRI"
DELISTED_AFTER = 20  # 距資料末端缺席這麼多交易日以上，視為下市
_ATTEMPTS = 3
_SHARE_KINDS = ("split", "capital_reduction", "stock_dividend", "cash_and_stock", "other")
_NET = {
    "foreign_net": ("foreign_buy", "foreign_sell"),
    "trust_net": ("investment_trust_buy", "investment_trust_sell"),
    "dealer_net": ("dealer_buy", "dealer_sell"),
}


class PanelError(ValueError):
    """正本的資料讓面板建不起來；訊息可直接給使用者看。"""


class StalePanel(RuntimeError):
    """讀取期間資料版本變了，要用新版本重建。"""


def load_panel(settings: Settings) -> Panel:
    """讀取前後的資料版本不同（collector 正在寫）就重讀。"""
    store = ParquetStore(settings_=settings)
    for _ in range(_ATTEMPTS):
        version = store.data_version()
        if version is None:
            raise PanelError("尚無日K資料")
        try:
            panel = _build(store, version, settings)
        except FileNotFoundError:
            continue
        if store.data_version() == version:
            return panel
    raise PanelError("正本資料持續更新中，請稍後重新送出")


# ---------------------------------------------------------------- 逐年填入


def _years(store: ParquetStore, table: str, schema: dict[str, pl.DataType]) -> Iterator[pl.DataFrame]:
    for path in store.normalized_files(table):
        # 舊分割檔的全空欄是 Null 型別，讀進來就轉型
        yield pl.read_parquet(path, columns=list(schema)).select(pl.col(n).cast(t) for n, t in schema.items())


def _all(store: ParquetStore, table: str, schema: dict[str, pl.DataType]) -> pl.DataFrame:
    """小表整張讀進來；還沒有資料時是空表。"""
    return pl.concat([pl.DataFrame(schema=schema), *_years(store, table, schema)])


class _Grid:
    """（日期, 代碼）→ 矩陣座標。"""

    def __init__(self, days: Iterable[date], symbols: Iterable[str]) -> None:
        self.rows = pl.DataFrame({"date": list(days)}, schema={"date": pl.Date}).with_row_index("_r")
        self.cols = pl.DataFrame({"symbol": list(symbols)}, schema={"symbol": pl.Utf8}).with_row_index("_c")
        self.shape = (self.rows.height, self.cols.height)

    def locate(self, frame: pl.DataFrame) -> tuple[pl.DataFrame, np.ndarray, np.ndarray]:
        placed = frame.join(self.rows, on="date", how="inner").join(self.cols, on="symbol", how="inner")
        return placed, placed["_r"].to_numpy(), placed["_c"].to_numpy()

    def empty(self, dtype: type = np.float64) -> FloatMatrix:
        return np.full(self.shape, np.nan, dtype=dtype, order="F")


def _axes(store: ParquetStore, index: pl.DataFrame) -> _Grid:
    days: set[date] = set()
    symbols: set[str] = set()
    for year in _years(store, "daily", {"symbol": pl.Utf8, "date": pl.Date}):
        days.update(year["date"].unique())
        symbols.update(year["symbol"].unique())
    if not days:
        raise PanelError("正本沒有日K資料")
    first, last = min(days), max(days)  # 指數可能比日K早一步入庫，只補中間的日子
    days.update(day for day in index["date"].to_list() if first <= day <= last)
    return _Grid(sorted(days), sorted(symbols))


def _index(store: ParquetStore) -> pl.DataFrame:
    schema = {"index_id": pl.Utf8, "date": pl.Date, "close": pl.Float64}
    return _all(store, "index_daily", schema).filter((pl.col("index_id") == BENCHMARK_ID) & pl.col("close").is_finite() & (pl.col("close") > 0))


def _prices(store: ParquetStore, grid: _Grid) -> tuple[dict[str, FloatMatrix], np.ndarray, np.ndarray]:
    """（開高低收, 有掛牌的格子, 每檔第一筆官方行情的列號；沒有官方行情為 0）。"""
    schema = {"symbol": pl.Utf8, "date": pl.Date, "source": pl.Utf8, **dict.fromkeys(PRICES, pl.Float64)}
    matrices = {name: grid.empty() for name in PRICES}
    listed = np.zeros(grid.shape, dtype=np.bool_, order="F")
    official = np.full(grid.shape[1], grid.shape[0], dtype=np.int64)
    positive = {name: pl.col(name).is_finite() & (pl.col(name) > 0) for name in PRICES}
    for year in _years(store, "daily", schema):
        year = year.with_columns(
            pl.when(positive["close"]).then(pl.when(positive[name]).then(pl.col(name)).otherwise(pl.col("close"))).alias(name)
            for name in PRICES
        )
        placed, r, c = grid.locate(year)
        listed[r, c] = True
        for name, matrix in matrices.items():
            matrix[r, c] = placed[name].fill_null(np.nan).to_numpy()
        first = placed.filter(price_jumps.OFFICIAL).group_by("_c").agg(pl.col("_r").min())
        at = first["_c"].to_numpy()
        official[at] = np.minimum(official[at], first["_r"].to_numpy())
    official[official == grid.shape[0]] = 0
    return matrices, listed, official


# ---------------------------------------------------------------- 復權、異常、下市


def _events(store: ParquetStore) -> pl.DataFrame:
    events = store.read_normalized("adj_event").select("symbol", "ex_date", "prev_close", "ref_price", "kind")
    valid = pl.all_horizontal(pl.col(n).is_finite() & (pl.col(n) > 0) for n in ("prev_close", "ref_price")).fill_null(False)
    broken = events.filter(~valid | pl.col("ex_date").is_null())
    if broken.height or events.select(pl.struct("symbol", "ex_date").is_duplicated().any()).item():
        raise PanelError(f"復權事件資料有誤：{broken['symbol'].to_list()[:5] or '同一天有重複事件'}")
    return events.sort("symbol", "ex_date")


def _located(events: pl.DataFrame, grid: _Grid) -> pl.DataFrame:
    """事件附上標的欄號與生效列號（ex_date 當天或之後的第一個交易日）。"""
    rows = grid.rows["date"].search_sorted(events["ex_date"], side="left")
    return events.with_columns(rows.alias("_r")).join(grid.cols, on="symbol", how="inner", maintain_order="left")


def _factors(events: pl.DataFrame, shape: tuple[int, int]) -> FloatMatrix:
    factor = np.ones(shape, dtype=np.float64, order="F")
    running: dict[int, float] = {}
    for c, r, prev, ref in events.select("_c", "_r", "prev_close", "ref_price").iter_rows():
        running[c] = running.get(c, 1.0) * (1.0 / (ref / prev))
        factor[r:, c] = running[c]
    return factor


def _share_events(events: pl.DataFrame) -> list[tuple[int, int, float]]:
    """會改變股數的事件：生效後的股數要乘上 `參考價 ÷ 前收` 才回到原本的基準（B22）。

    同時配息的事件會多算進股息的部分（通常幾個百分點）。`other` 查不到股數倍率，用價格比例換算，
    等同改用成交金額比較。
    """
    changed = events.filter(pl.col("kind").is_in(_SHARE_KINDS))
    return [(c, r, ref / prev) for c, r, prev, ref in changed.select("_c", "_r", "prev_close", "ref_price").iter_rows()]


def _final_days(close: FloatMatrix, listed: np.ndarray) -> np.ndarray:
    """每段掛牌期間的最後有價日：之後缺席過久（重新掛牌算另一段），或到資料末端已缺席 20 個交易日以上。"""
    days, count = close.shape
    final = np.zeros((days, count), dtype=np.bool_, order="F")
    for c in range(count):
        rows = np.flatnonzero(listed[:, c])
        if not rows.size:
            continue
        ends = rows[:-1][np.diff(rows) - 1 > price_jumps.RELISTED_AFTER]
        if days - 1 - rows[-1] >= DELISTED_AFTER:
            ends = np.append(ends, rows[-1])
        for end in ends:
            priced = np.flatnonzero(~np.isnan(close[: end + 1, c]))
            if priced.size:
                final[priced[-1], c] = True
    return final


def _jumps(
    grid: _Grid, close: FloatMatrix, factor: FloatMatrix, listed: np.ndarray, columns: np.ndarray, limits: price_jumps.PriceLimits
) -> pl.DataFrame:
    """B10。先用單日上限粗篩，只把有嫌疑的標的交給 `price_jumps`（規則只有那一份）。"""
    single = grid.rows.select(limits.rate(pl.col("date")).alias("rate"))["rate"].to_numpy() + limits.tolerance
    suspects = []
    for c in columns:
        rows = np.flatnonzero(~np.isnan(close[:, c]))
        adjusted = close[rows, c] * factor[rows, c]
        with np.errstate(divide="ignore", invalid="ignore"):
            change = np.abs(adjusted[1:] / adjusted[:-1] - 1.0)
        if (change > single[rows[1:]]).any() or (np.diff(rows) > price_jumps.RELISTED_AFTER).any():
            suspects.append(c)
    if not suspects:
        return pl.DataFrame(schema=price_jumps.JUMP_SCHEMA)
    at = np.array(suspects)
    r, k = np.nonzero(listed[:, at])
    frame = pl.DataFrame(
        {"symbol": grid.cols["symbol"].gather(at[k]), "date": grid.rows["date"].gather(r), "close": close[r, at[k]],
         "factor": factor[r, at[k]]}
    ).with_columns(pl.col("close").fill_nan(None))
    return price_jumps.find_jumps(frame, price_jumps.sessions_of(grid.rows["date"]), limits)


def _build(store: ParquetStore, version: str, settings: Settings) -> Panel:
    index = _index(store)
    grid = _axes(store, index)
    prices, listed, official = _prices(store, grid)
    excluded = {}
    symbols = grid.cols["symbol"].to_list()
    for c in np.flatnonzero(official):  # B8：興櫃時期
        dropped = int(listed[: official[c], c].sum())
        if dropped:
            excluded[symbols[c]] = dropped
            listed[: official[c], c] = False
            for matrix in prices.values():
                matrix[: official[c], c] = np.nan

    info = grid.cols.join(store.read_normalized("instrument"), on="symbol", how="left", maintain_order="left")
    categories = [classify(s, i) for s, i in info.select("symbol", "industry").iter_rows()]
    stock = np.array([category == "stock" for category in categories])
    common = grid.cols.select(price_jumps.is_common(pl.col("symbol")))["symbol"].to_numpy() & stock

    events = _events(store)
    located = _located(events, grid)
    factor = _factors(located, grid.shape)
    limits = price_jumps.load_price_limits(settings.contracts_dir)
    jumps = _jumps(grid, prices["close"], factor, listed, np.flatnonzero(common), limits)
    placed, r, c = grid.locate(jumps)
    for row, col, change in zip(r, c, placed["return"], strict=True):
        factor[row:, col] *= 1.0 / (1.0 + change)

    benchmark = grid.rows.join(index, on="date", how="left", maintain_order="left")["close"].fill_null(np.nan).to_numpy()
    return Panel(
        data_version=version,
        days=grid.rows["date"].to_list(),
        symbols=symbols,
        names=[name or symbol for symbol, name in info.select("symbol", "name").iter_rows()],
        categories=categories,
        common=common,
        industries=industry.industries(symbols, dict(info.select("symbol", "industry").iter_rows()), _all(store, "monthly_revenue", industry.SCHEMA)),
        **prices,
        factor=factor,
        listed=listed,
        final=_final_days(prices["close"], listed),
        share_ratio=_share_events(located),
        benchmark=benchmark,
        excluded=excluded,
        jumps=jumps,
        limits=limits,
        event_span=(events["ex_date"].min(), events["ex_date"].max()) if events.height else None,
        loader=lambda panel, name: _load_extra(store, grid, panel, name),
    )


# ---------------------------------------------------------------- 價格以外的欄位


def _load_extra(store: ParquetStore, grid: _Grid, panel: Panel, name: str) -> dict[str, FloatMatrix]:
    if name not in FIELDS or name in PRICES or name in ATTRIBUTES:
        raise KeyError(name)
    table = FIELDS[name].table
    try:
        if table == "issued_shares":
            loaded = _market_cap(store, grid, panel)
        elif table == "monthly_revenue":
            loaded = revenue.daily_fields(_all(store, table, revenue.SCHEMA), grid.rows["date"], grid.cols, panel.listed)
        else:
            loaded = _table(store, grid, panel, table)
    except FileNotFoundError as exc:
        raise StalePanel(str(exc)) from exc
    if store.data_version() != panel.data_version:
        raise StalePanel("資料版本已更新")
    return loaded


def _table(store: ParquetStore, grid: _Grid, panel: Panel, table: str) -> dict[str, FloatMatrix]:
    if table == "daily":
        sources = {"volume": pl.col("volume_shares"), "turnover": pl.col("turnover_twd")}
        columns = ["volume_shares", "turnover_twd"]
    elif table == "institutional":
        sources = {name: pl.col(buy) - pl.col(sell) for name, (buy, sell) in _NET.items()}
        columns = [column for pair in _NET.values() for column in pair]
    else:
        sources = {name: pl.col(name) for name in ("margin_balance", "short_balance")}
        columns = list(sources)
    # 不是價格，單精度（相對誤差 6e-8）就夠，記憶體減半
    matrices = {name: grid.empty(np.float32) for name in sources}
    for year in _years(store, table, {"symbol": pl.Utf8, "date": pl.Date, **dict.fromkeys(columns, pl.Float64)}):
        placed, r, c = grid.locate(year.select("symbol", "date", *(e.alias(n) for n, e in sources.items())))
        for name, matrix in matrices.items():
            matrix[r, c] = placed[name].fill_null(np.nan).to_numpy()
    if table == "institutional":  # 官方表只列有進出的個股：當天有資料、這一檔沒有列＝沒有進出
        covered = ~np.isnan(matrices["foreign_net"]).all(axis=1)
        for matrix in matrices.values():
            matrix[covered] = np.nan_to_num(matrix[covered], nan=0.0)
    for name, matrix in matrices.items():
        matrix[~panel.listed] = np.nan
        if name != "turnover":
            for c, r, ratio in panel.share_ratio:
                matrix[r:, c] *= ratio
    return matrices


def _market_cap(store: ParquetStore, grid: _Grid, panel: Panel) -> dict[str, FloatMatrix]:
    """市值與名次：第 t 日用早於 t 的最近一次快照（ADR 0009）。"""
    cap, rank = grid.empty(np.float32), grid.empty(np.float32)
    try:
        ranked = membership(store, panel.days[0], panel.days[-1], top_n=1_000_000)
    except NoUsableSnapshot:
        return {"market_cap": cap, "market_cap_rank": rank}
    snapshots = ranked["snapshot_date"].unique().sort()
    starts = grid.rows["date"].search_sorted(snapshots, side="right").to_list()
    ends = [*starts[1:], grid.shape[0]]
    for snapshot, start, end in zip(snapshots, starts, ends, strict=True):
        own = ranked.filter(pl.col("snapshot_date") == snapshot).join(grid.cols, on="symbol", how="inner")
        cols = own["_c"].to_numpy()
        cap[start:end, cols] = own["market_cap_twd"].to_numpy()
        rank[start:end, cols] = own["rank"].to_numpy()
    return {"market_cap": cap, "market_cap_rank": rank}
