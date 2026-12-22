"""每日價量與指數入庫：`prices`（盤後暫值）與 `prices_final`（最終成交量）。

上市、上櫃依序寫入；後者失敗時前者保留，重跑冪等。`IngestState` 只在正本寫成功後更新。
每支官方端點抓完立刻解析，失敗時 `ctx.official.last` 就是出問題的回應（daemon 據此保存現場）。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import time

import polars as pl

from kstock.adapters import tpex, twse
from kstock.ingest.gate import commit
from kstock.ingest.job import IngestState, JobContext, JobResult
from kstock.ingest.trading_calendar import raise_no_data
from kstock.obs import UpstreamNotReady, UpstreamSchemaChanged, get_logger, log_event

TPEX_FINAL_TIME = time(17, 46)  # 上櫃行情在此之後才是最終量（單次抓取即採用）
FETCH_GAP_SECONDS = 60  # 上市兩次抓取的間隔
_TWSE_INDEX_IDS = {"TAIEX", "TAIEX_TRI"}

_log = get_logger("ingest", "prices")
Floors = Mapping[tuple[str, str], int] | None


# ---------------------------------------------------------------- 官方表


def _mi_index(ctx: JobContext) -> dict:
    params = {"date": f"{ctx.trade_date:%Y%m%d}", "type": "ALLBUT0999"}
    return twse.fetch_rwd(ctx.official, "MI_INDEX", params, ctx.settings.twse_base_url)


def twse_quotes(ctx: JobContext) -> pl.DataFrame | None:
    return twse.parse_mi_index_quotes(_mi_index(ctx), ctx.trade_date)


def tpex_quotes(ctx: JobContext) -> pl.DataFrame | None:
    return tpex.parse_daily_quotes(tpex.fetch(ctx.official, "dailyQuotes", ctx.trade_date), ctx.trade_date)


class _Batch:
    """累計一次工作寫入的列數與變動代碼。"""

    def __init__(self, ctx: JobContext, floors: Floors) -> None:
        self.ctx, self.floors = ctx, floors
        self.rows: dict[str, int] = {}
        self.symbols: set[str] = set()
        self.indexes: set[str] = set()

    def commit(self, table: str, market: str | None, frame: pl.DataFrame) -> None:
        diff = commit(self.ctx, table, market, frame, self.floors)
        label = f"{table}:{market}" if market else table
        self.rows[label] = self.rows.get(label, 0) + frame.height
        (self.indexes if table == "index_daily" else self.symbols).update(diff.changed_ids)

    def result(self, **detail) -> JobResult:
        return JobResult(
            rows=sum(self.rows.values()),
            changed_symbols=frozenset(self.symbols),
            detail={"rows": self.rows, "changed_indexes": sorted(self.indexes), **detail},
        )


def _twse_indices(payload: dict, ctx: JobContext) -> pl.DataFrame:
    indices = twse.parse_mi_index_indices(payload, ctx.trade_date)
    if missing := _TWSE_INDEX_IDS - set(indices["index_id"]):
        raise UpstreamSchemaChanged(f"MI_INDEX 指數表缺 {sorted(missing)}")
    return indices


def _after_listed(batch: _Batch, payload: dict, *, final: bool) -> pl.DataFrame:
    """上市價量寫完之後：取上市指數 → 寫上櫃價量 →（最終值才記 `final_through`）。回傳上市指數。"""
    ctx = batch.ctx
    day = ctx.trade_date
    indices = _twse_indices(payload, ctx)
    otc = tpex_quotes(ctx)
    if otc is None:
        raise_no_data(ctx, "上櫃行情", lambda: twse_quotes(ctx) is not None)
    batch.commit("daily", "OTC", otc)
    if final:
        IngestState.load(ctx.settings).with_final(day).save(ctx.settings)
    return indices


def _index_step(batch: _Batch, indices: pl.DataFrame, *, require_all: bool) -> list[str]:
    """加權指數開高低收、櫃買指數。回傳暫缺的指數；`require_all` 時缺任一個就是尚未公布。"""
    ctx = batch.ctx
    day = ctx.trade_date
    payload = twse.fetch_rwd(ctx.official, "MI_5MINS_HIST", {"date": f"{day:%Y%m}01"}, ctx.settings.twse_base_url)
    history = twse.parse_taiex_history(payload, day)
    if history.height:
        indices = pl.concat([history, indices.filter(pl.col("index_id") != "TAIEX")])
    elif require_all:
        raise UpstreamNotReady(f"{day} 加權指數開高低收尚未公布")
    else:
        log_event(_log, "WARNING", "index_missing", f"{day} 加權指數暫以收盤價入庫", source="twse", trade_date=day)
    batch.commit("index_daily", None, indices)

    tpex_index = tpex.parse_index_history(tpex.fetch(ctx.official, "inx", day), day)
    if tpex_index.height:
        batch.commit("index_daily", None, tpex_index)
        return []
    if require_all:
        raise UpstreamNotReady(f"{day} 櫃買指數尚未公布")
    log_event(_log, "WARNING", "index_missing", f"{day} 櫃買指數尚未公布", source="tpex", trade_date=day)
    return ["TPEX"]


# ---------------------------------------------------------------- 工作


def prices(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """收盤後入庫。當天寫的是暫值；過去日期直接視為最終值。

    當天的最終量已入庫時改走 `prices_final`，不讓暫值覆寫最終值。
    """
    day = ctx.trade_date
    state = IngestState.load(ctx.settings)
    final = day < ctx.clock().date()
    if not final and state.final_through is not None and day <= state.final_through:
        return prices_final(ctx, floors=floors)

    batch = _Batch(ctx, floors)
    payload = _mi_index(ctx)
    listed = twse.parse_mi_index_quotes(payload, day)
    if listed is None:
        raise_no_data(ctx, "上市行情", lambda: tpex_quotes(ctx) is not None)
    batch.commit("daily", "TSE", listed)
    if not final:
        state.with_provisional(day).save(ctx.settings)
    indices = _after_listed(batch, payload, final=final)
    missing = _index_step(batch, indices, require_all=final)
    return batch.result(final=final, missing_index=missing)


def prices_final(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """最終成交量入庫。

    上市：鉅額交易明細（BFIAUU）已公布，且相隔 60 秒的兩次行情表內容相同才採用。
    上櫃：17:46 後抓一次即採用。
    """
    day = ctx.trade_date
    now = ctx.clock()
    state = IngestState.load(ctx.settings)
    if day < now.date() and state.final_through is not None and day <= state.final_through:
        return JobResult(detail={"skipped": "already_final"})
    if day == now.date() and now.time() < TPEX_FINAL_TIME:
        raise UpstreamNotReady(f"{day} 的最終成交量要到 {TPEX_FINAL_TIME:%H:%M} 之後才齊")

    first = twse.mi_index_quote_table(_mi_index(ctx), day)
    if first is None:
        raise_no_data(ctx, "上市行情", lambda: tpex_quotes(ctx) is not None)
    blocks = twse.fetch_rwd(
        ctx.official, "BFIAUU", {"date": f"{day:%Y%m%d}", "selectType": "S"}, ctx.settings.twse_base_url
    )
    if not twse.parse_bfiauu_rows(blocks, day):
        raise UpstreamNotReady(f"{day} 鉅額交易明細尚未公布")
    ctx.sleep(FETCH_GAP_SECONDS)
    payload = _mi_index(ctx)
    if twse.mi_index_quote_table(payload, day) != first:
        raise UpstreamNotReady(f"{day} 上市行情兩次抓取不一致，數字還在更新")

    batch = _Batch(ctx, floors)
    batch.commit("daily", "TSE", twse.parse_mi_index_quotes(payload, day))
    _index_step(batch, _after_listed(batch, payload, final=True), require_all=True)
    return batch.result(final=True)
