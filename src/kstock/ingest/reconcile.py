"""`cross_check`：次一交易日重抓官方表，以更正後的值覆寫正本。

`ctx.trade_date` 是**被校驗的資料日**（不是執行日）。逐筆差異寫到
`<data_dir>/quality/cross_check-YYYY-MM-DD.json`。
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path

import polars as pl

from kstock.ingest.audit import read_between
from kstock.ingest.chips import tpex_institutional, tpex_margin, twse_institutional, twse_margin
from kstock.ingest.daily_prices import tpex_quotes, twse_quotes
from kstock.ingest.gate import commit
from kstock.ingest.job import IngestState, JobContext, JobResult
from kstock.ingest.trading_calendar import raise_no_data
from kstock.obs import UpstreamNotReady, get_logger, log_event

_SOURCES = (
    ("daily", "TSE", "上市行情", twse_quotes),
    ("daily", "OTC", "上櫃行情", tpex_quotes),
    ("institutional", "TSE", "上市三大法人", twse_institutional),
    ("institutional", "OTC", "上櫃三大法人", tpex_institutional),
    ("margin", "TSE", "上市融資融券", twse_margin),
    ("margin", "OTC", "上櫃融資融券", tpex_margin),
)
_OFFICIAL_SOURCE = {"TSE": "twse", "OTC": "tpex"}

_log = get_logger("quality", "cross_check")
Floors = Mapping[tuple[str, str], int] | None


def _refetch(ctx: JobContext, floors: Floors) -> dict:
    """重抓官方表覆寫正本；回傳差異。"""
    day = ctx.trade_date
    conflicts, gone, changed, added = [], [], set(), 0
    for table, market, what, source in _SOURCES:
        frame = source(ctx)
        if frame is None:
            other = tpex_quotes if market == "TSE" else twse_quotes
            raise_no_data(ctx, what, lambda probe=other: probe(ctx) is not None)
        before = read_between(ctx.store, table, day, day).filter(pl.col("source") == _OFFICIAL_SOURCE[market])
        gone += [{"table": table, "market": market, "symbol": s}
                 for s in sorted(set(before["symbol"]) - set(frame["symbol"]))]
        diff = commit(ctx, table, market, frame, floors)
        conflicts += [{"table": table, "market": market, **c} for c in diff.conflicts]
        added += len(diff.added)
        changed |= diff.changed_ids
        if (table, market) == ("daily", "OTC"):
            IngestState.load(ctx.settings).with_final(day).save(ctx.settings)
    return {"official": conflicts, "missing_upstream": gone, "added": added, "changed": changed}


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def cross_check(ctx: JobContext, *, floors: Floors = None) -> JobResult:
    """校驗 `ctx.trade_date`：官方重抓覆寫 → 差異報告。"""
    day = ctx.trade_date
    if day >= ctx.clock().date():
        raise UpstreamNotReady(f"{day} 要到次一日才能校驗")
    official = _refetch(ctx, floors)
    changed = official.pop("changed")
    path = Path(ctx.settings.data_dir) / "quality" / f"cross_check-{day}.json"
    _write_report(path, {"date": day, "run_id": ctx.run_id, **official})
    conflicts = len(official["official"])
    if conflicts:
        log_event(_log, "WARNING", "data_conflict", f"{day} 官方更正 {conflicts} 筆",
                  error_type="data_conflict", trade_date=day, rows=conflicts, report=path)
    return JobResult(
        rows=conflicts + official["added"],
        changed_symbols=frozenset(changed),
        detail={
            "mismatch": conflicts,  # daemon 以此更新健康狀態
            "official_conflicts": conflicts,
            "added": official["added"],
            "report": str(path),
        },
    )
