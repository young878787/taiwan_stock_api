"""每週日的參考資料更新（jobs.json `weekly_refresh`）。

依序：instrument 參考表、終止上市＋終止上櫃清單（新 manifest）、今年與明年的交易日曆、
覆蓋率摘要、行情資料庫與快取檔逐年比對、12 月的成本表期限提醒（R13）。各步驟互不相依：某一步失敗仍跑完其餘步驟，
最後拋出第一個例外讓 daemon 記失敗並重試（每一步都可重跑）。

FinMind 抓 instrument 失敗時：庫內已有 instrument 表就保留舊檔、記警告、**不算失敗**；
庫內完全沒有這張表才算失敗。
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from kstock.adapters import tpex
from kstock.adapters.finmind import FinMindAdapter
from kstock.coverage import build_report, summarize
from kstock.ingest.job import JobContext, JobResult
from kstock.ingest.trading_calendar import refresh_calendar
from kstock.instruments import run_instruments
from kstock.obs import (
    NetworkError,
    UpstreamNotReady,
    UpstreamSchemaChanged,
    classify,
    get_logger,
    log_event,
)
from kstock.obs.alerts import AlertStore
from kstock.universe_history import TERMINATED_URL, parse_terminated_csv

TPEX_DELISTED_SINCE = 2007  # 上櫃行情回補起點（2007-04-23）所在年度

_log = get_logger("ingest", "weekly_refresh")


def _instrument(ctx: JobContext) -> int | str:
    settings = ctx.settings
    try:
        adapter = FinMindAdapter(
            token=settings.finmind_token, base_url=settings.finmind_base_url,
            volume_unit=settings.finmind_volume_unit,
        )
        rows = run_instruments(adapter, ctx.store)
        if rows:
            return rows
        reason = "回應 0 列（dataset 可能改版）"
    except Exception as exc:  # FinMind 是外部服務：任何失敗都走同一條「保留舊檔」路徑
        reason = f"{type(exc).__name__}: {exc}"  # 日誌層會遮罩網址裡的 token
    if not ctx.store.normalized_files("instrument"):
        raise NetworkError("instrument 抓取失敗且庫內沒有舊檔")
    log_event(_log, "WARNING", "instrument_refresh_failed", f"instrument 抓取失敗，保留舊檔：{reason}",
              source="finmind")
    return "kept_old"


def _twse_terminated(ctx: JobContext) -> pl.DataFrame:
    params = {"lang": "zh", "startYear": "", "type": "csv"}
    raw = ctx.official.get("twse", "suspendListing", TERMINATED_URL, params)
    frame = parse_terminated_csv(raw.body.decode("cp950", errors="replace"))
    if frame.is_empty():  # 官方清單從 2001 年起，不可能是空的
        raise UpstreamSchemaChanged(f"終止上市清單解析不出任何列（{len(raw.body)} bytes）")
    return frame.with_columns(source=pl.lit("twse_terminated"))


def _tpex_delisted(ctx: JobContext, this_year: int) -> pl.DataFrame:
    records = []
    for year in range(TPEX_DELISTED_SINCE, this_year + 1):
        records += tpex.parse_delisted(tpex.fetch_delisted(ctx.official, year))
    schema = {"symbol": pl.Utf8, "name": pl.Utf8, "delist_date": pl.Date}
    return pl.DataFrame(records, schema=schema).with_columns(source=pl.lit("tpex_delisted"))


def _replace_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _delisted(ctx: JobContext, today: date) -> int:
    """兩份官方清單都抓齊才寫：半套清單會讓覆蓋率與回補誤判。"""
    frame = pl.concat([_twse_terminated(ctx), _tpex_delisted(ctx, today.year)]).sort("delist_date", "symbol")
    folder = Path(ctx.settings.data_dir) / "universe" / "manifests"
    _replace_text(folder / f"delisted_official_{today:%Y%m%d}.csv", frame.write_csv())
    return frame.height


def _calendar(ctx: JobContext, today: date) -> list[int]:
    years = []
    for year in (today.year, today.year + 1):
        try:
            refresh_calendar(ctx, year)
        except UpstreamNotReady:
            if year == today.year:
                raise
            log_event(_log, "INFO", "calendar_not_published", f"{year} 年休市日尚未公布，略過")
            continue
        years.append(year)
    return years


def _coverage(ctx: JobContext, today: date) -> str:
    report = build_report(ctx.settings, end=today - timedelta(days=1))
    path = Path(ctx.settings.data_dir) / "quality" / "coverage.json"
    _replace_text(path, json.dumps(summarize(report), ensure_ascii=False, indent=1))
    return str(path)


def _cost_reminder(ctx: JobContext, today: date) -> bool:
    """12 月發一筆黃燈（同一年只有一筆）：列出成本表目前生效、有期限的區段與待立法項目。"""
    if today.month != 12:
        return False
    contract = Path(ctx.settings.project_root) / "contracts" / "cost_schedule.json"
    entries = json.loads(contract.read_text(encoding="utf-8"))["entries"]
    expiring = sorted(
        (e["effective_to"], e["category"]) for e in entries
        if e["effective_to"] and e["effective_from"] <= today.isoformat() <= e["effective_to"]
    )
    pending = sorted(
        (e["effective_from"], e["category"]) for e in entries if e["status"] == "pending_legislation"
    )
    message = (
        "年底查證成本表期限（contracts/cost_schedule.json）。生效中的期限："
        + ("、".join(f"{category} 至 {until}" for until, category in expiring) or "無")
        + "；待立法："
        + ("、".join(f"{category} 自 {since}" for since, category in pending) or "無")
    )
    AlertStore.from_settings(ctx.settings, clock=ctx.clock).raise_alert(
        "cost_schedule_review", str(today.year), "yellow", message, run_id=ctx.run_id
    )
    return True


def _verify_cache(ctx: JobContext) -> int:
    """逐表逐年比對資料庫與 Parquet 快取檔；不符就發紅燈，由人判斷是哪一邊被動過（不自動重建）。"""
    different = [str(partition) for partition in ctx.store.verify()]
    alerts = AlertStore.from_settings(ctx.settings, clock=ctx.clock)
    if different:
        message = f"行情資料庫與快取檔內容不符：{'、'.join(different[:10])}（共 {len(different)} 個）"
        log_event(_log, "ERROR", "market_cache_mismatch", message, partitions=different)
        alerts.raise_alert("market_cache_mismatch", "normalized", "red", message, run_id=ctx.run_id)
    else:
        alerts.resolve("market_cache_mismatch", "normalized")
    return len(different)


def weekly_refresh(ctx: JobContext) -> JobResult:
    today = ctx.clock().date()
    steps: dict[str, Callable[[], object]] = {
        "instrument": lambda: _instrument(ctx),
        "delisted": lambda: _delisted(ctx, today),
        "calendar_years": lambda: _calendar(ctx, today),
        "coverage": lambda: _coverage(ctx, today),  # 放在清單與日曆之後，用到最新的
        "cache_mismatch": lambda: _verify_cache(ctx),
        "cost_reminder": lambda: _cost_reminder(ctx, today),
    }
    detail: dict[str, object] = {}
    failure: Exception | None = None
    for name, step in steps.items():
        try:
            detail[name] = step()
        except Exception as exc:  # 一步失敗不擋其他步驟，最後再拋出
            log_event(_log, "ERROR", "weekly_step_failed", f"{name} 失敗：{type(exc).__name__}: {exc}",
                      error_type=classify(exc), step=name)
            failure = failure or exc
    if failure:
        raise failure
    instrument = detail["instrument"]
    rows = (instrument if isinstance(instrument, int) else 0) + detail["delisted"]
    return JobResult(rows=rows, detail=detail)
