"""籌碼入庫：`institutional`（三大法人）、`margin`（融資融券）與 `issued_shares`（發行股數）。

上市、上櫃依序寫入。`issued_shares` 有 `market` 文字欄，欄值檢查在本檔；
列數門檻、隔離與稽核沿用 `ingest.gate` 的作法。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date

import polars as pl

from kstock.adapters import tpex, twse
from kstock.ingest.audit import Diff, diff_rows, write_audited
from kstock.ingest.daily_prices import tpex_quotes, twse_quotes
from kstock.ingest.gate import baseline_rows, commit, count_problems
from kstock.ingest.job import JobContext, JobResult
from kstock.ingest.trading_calendar import raise_no_data
from kstock.obs import QualityGateFailed, get_logger, log_event

Floors = Mapping[tuple[str, str], int] | None
Source = Callable[[JobContext], pl.DataFrame | None]
Commit = Callable[[JobContext, str, str, pl.DataFrame, Floors], Diff]

_gate_log = get_logger("quality", "gate")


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


def twse_issued_shares(ctx: JobContext) -> pl.DataFrame | None:
    return twse.parse_mi_qfiis(_rwd(ctx, "MI_QFIIS", selectType="ALLBUT0999"), ctx.trade_date)


def tpex_issued_shares(ctx: JobContext) -> pl.DataFrame | None:
    return tpex.parse_issued_shares(tpex.fetch(ctx.official, "dailyQuotes", ctx.trade_date), ctx.trade_date)


def check_shares(frame: pl.DataFrame, day: date) -> list[str]:
    """`issued_shares` 的欄值檢查；回傳問題清單（空 ＝ 通過）。"""
    rules = [
        ("日期與交易日不符", pl.col("date") != day),
        ("發行股數缺值或不大於 0", pl.col("shares_issued").is_null() | (pl.col("shares_issued") <= 0)),
        ("市場別缺值", ~pl.col("market").is_in(["TSE", "OTC"]).fill_null(False)),
    ]
    problems = []
    for message, condition in rules:
        bad = frame.filter(condition.fill_null(False))
        if bad.height:
            problems.append(f"{message}：{bad.height} 列，如 {bad['symbol'].head(3).to_list()}")
    if frame.select("symbol", "date").is_duplicated().any():
        problems.append("鍵重複")
    return problems


def shares_count_problems(market: str, rows: int, baseline: int, floors: Floors = None) -> list[str]:
    """列數門檻沿用 `daily`（兩者名單規模相同）；`floors` 可用 ("issued_shares", market) 覆寫下限。"""
    override = (floors or {}).get(("issued_shares", market))
    return count_problems("daily", market, rows, baseline, None if override is None else {("daily", market): override})


def _commit_shares(ctx: JobContext, table: str, market: str, frame: pl.DataFrame, floors: Floors) -> Diff:
    baseline = baseline_rows(ctx.store, table, market, ctx.trade_date)
    problems = check_shares(frame, ctx.trade_date) + shares_count_problems(market, frame.height, baseline, floors)
    if problems:
        path = ctx.store.write_quarantine(table, frame, ctx.run_id)
        message = f"{table}／{market} 未通過品質閘門：{'；'.join(problems)}"
        log_event(_gate_log, "ERROR", "gate_failed", message, error_type="quality_gate", trade_date=ctx.trade_date,
                  rows=frame.height, table=table, market=market, problems=problems, quarantine=path)
        raise QualityGateFailed(message)
    diff = diff_rows(ctx.store, table, frame)
    write_audited(ctx, table, frame)
    return diff


def _ingest(
    ctx: JobContext, table: str, what: str, listed: Source, otc: Source, floors: Floors, save: Commit = commit
) -> JobResult:
    rows: dict[str, int] = {}
    changed: set[str] = set()
    for market, label, source, other in (("TSE", "上市", listed, tpex_quotes), ("OTC", "上櫃", otc, twse_quotes)):
        frame = source(ctx)
        if frame is None:
            raise_no_data(ctx, f"{label}{what}", lambda probe=other: probe(ctx) is not None)
        changed |= save(ctx, table, market, frame, floors).changed_ids
        rows[f"{table}:{market}"] = frame.height
    return JobResult(rows=sum(rows.values()), changed_symbols=frozenset(changed), detail={"rows": rows})


def institutional(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """三大法人買賣股數。上櫃官方只回溯到 2014-12-01。"""
    return _ingest(ctx, "institutional", "三大法人", twse_institutional, tpex_institutional, floors)


def margin(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """融資融券餘額與買賣（股）。"""
    return _ingest(ctx, "margin", "融資融券", twse_margin, tpex_margin, floors)


def issued_shares(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """發行股數（市值排名用）。上市取 MI_QFIIS，上櫃取行情表附帶欄位。"""
    return _ingest(
        ctx, "issued_shares", "發行股數", twse_issued_shares, tpex_issued_shares, floors, save=_commit_shares
    )
