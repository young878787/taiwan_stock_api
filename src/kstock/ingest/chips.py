"""籌碼入庫：`institutional`（三大法人）與 `margin`（融資融券）。上市、上櫃依序寫入。"""

from __future__ import annotations

from collections.abc import Callable, Mapping

import polars as pl

from kstock.adapters import tpex, twse
from kstock.ingest.daily_prices import tpex_quotes, twse_quotes
from kstock.ingest.gate import commit
from kstock.ingest.job import JobContext, JobResult
from kstock.ingest.trading_calendar import raise_no_data

Floors = Mapping[tuple[str, str], int] | None
Source = Callable[[JobContext], pl.DataFrame | None]


def _rwd(ctx: JobContext, endpoint: str, **params: str) -> dict:
    query = {"date": f"{ctx.trade_date:%Y%m%d}", **params}
    return twse.fetch_rwd(ctx.official, endpoint, query, ctx.settings.twse_base_url)


def twse_institutional(ctx: JobContext) -> pl.DataFrame | None:
    day = ctx.trade_date
    if day >= twse.T86_START:
        return twse.parse_t86(_rwd(ctx, "T86", selectType="ALLBUT0999"), day)
    return twse.parse_institutional_split(*(_rwd(ctx, name) for name in ("TWT38U", "TWT44U", "TWT43U")), day)


def tpex_institutional(ctx: JobContext) -> pl.DataFrame | None:
    return tpex.parse_insti(tpex.fetch(ctx.official, "insti", ctx.trade_date), ctx.trade_date)


def twse_margin(ctx: JobContext) -> pl.DataFrame | None:
    return twse.parse_mi_margn(_rwd(ctx, "MI_MARGN", selectType="ALL"), ctx.trade_date)


def tpex_margin(ctx: JobContext) -> pl.DataFrame | None:
    return tpex.parse_margin(tpex.fetch(ctx.official, "margin", ctx.trade_date), ctx.trade_date)


def _ingest(ctx: JobContext, table: str, what: str, listed: Source, otc: Source, floors: Floors) -> JobResult:
    rows: dict[str, int] = {}
    changed: set[str] = set()
    for market, label, source, other in (("TSE", "上市", listed, tpex_quotes), ("OTC", "上櫃", otc, twse_quotes)):
        frame = source(ctx)
        if frame is None:
            raise_no_data(ctx, f"{label}{what}", lambda probe=other: probe(ctx) is not None)
        changed |= commit(ctx, table, market, frame, floors).changed_ids
        rows[f"{table}:{market}"] = frame.height
    return JobResult(rows=sum(rows.values()), changed_symbols=frozenset(changed), detail={"rows": rows})


def institutional(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """三大法人買賣股數。上櫃官方只回溯到 2014-12-01。"""
    return _ingest(ctx, "institutional", "三大法人", twse_institutional, tpex_institutional, floors)


def margin(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """融資融券餘額與買賣（股）。"""
    return _ingest(ctx, "margin", "融資融券", twse_margin, tpex_margin, floors)
