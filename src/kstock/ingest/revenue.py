"""月營收入庫（`monthly_revenue`，ADR 0018）：每日採集上個月的彙總報表，並提供回補共用的寫入規則。

- 更正以新值覆寫，舊值記在 audit；`first_seen` 一旦寫入就不變。
- 報表會拿掉後來下市的公司：只新增與更新，**不刪除**庫內舊列。
- 申報期限（次月 10 日，遇休市順延）以前只有部分公司是正常的；期限日之後家數仍明顯少於前一個月才視為尚未公布。
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from kstock.adapters import monthly_revenue as report
from kstock.config.settings import Settings
from kstock.ingest.audit import Diff, diff_rows, read_between, write_audited
from kstock.ingest.job import JobContext, JobResult
from kstock.ingest.trading_calendar import calendar_says
from kstock.models.schema import REVENUE_DUE_DAY
from kstock.obs import QualityGateFailed, UpstreamNotReady, get_logger, log_event
from kstock.storage.market import MarketStore
from kstock.storage.parquet import ParquetStore
from kstock.storage.stats import WriteStats

TABLE = "monthly_revenue"
MARKETS = ("TSE", "OTC")
RATIO = 0.95  # 期限日之後，家數至少要有前一個月的這個比例
_MAX_BLANK = 0.05  # 當月營收缺值的比例上限
_AMOUNTS = ("revenue_twd", "last_month_twd", "last_year_twd")
_LABELS = {"TSE": "上市", "OTC": "上櫃"}

_audit = get_logger("audit", "revenue")
_gate = get_logger("quality", "gate")


def previous_month(day: date) -> date:
    """`day` 的前一個月的第一天。"""
    return (day.replace(day=1) - timedelta(days=1)).replace(day=1)


def next_month(month: date) -> date:
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1)


def _is_session(store: ParquetStore, day: date) -> bool:
    known = calendar_says(store, day)
    return day.weekday() < 5 if known is None else known


def due_date(store: ParquetStore, month: date) -> date:
    """`month` 的營收申報期限：次月 10 日，遇休市順延到下一個交易日。"""
    day = next_month(month).replace(day=REVENUE_DUE_DAY)
    while not _is_session(store, day):
        day += timedelta(days=1)
    return day


def check_revenue(frame: pl.DataFrame, month: date) -> list[str]:
    """欄值檢查；回傳問題清單（空 ＝ 通過）。營收為負數是正常的。"""
    problems = []
    if other := frame.filter(pl.col("date") != month).height:
        problems.append(f"所屬月份不符：{other} 列")
    if frame.select("symbol", "date").is_duplicated().any():
        problems.append("鍵重複")
    if not frame.height:
        problems.append("沒有任何列")
    elif (blank := frame["revenue_twd"].null_count()) > frame.height * _MAX_BLANK:
        problems.append(f"當月營收缺值 {blank}／{frame.height} 列")
    return problems


def rows_of(store: ParquetStore, market: str, month: date) -> int:
    return read_between(store, TABLE, month, month).filter(pl.col("market") == market).height


def write_revenue(store: MarketStore, frame: pl.DataFrame, seen: date | None = None) -> tuple[WriteStats, Diff]:
    """寫正本：庫內已有的公司沿用原本的 `first_seen`（含空值），新出現的填 `seen`；被更正的舊值記 audit。"""
    known = read_between(store, TABLE, frame["date"].min(), frame["date"].max()).select(
        "symbol", "date", pl.col("first_seen").alias("_kept"), pl.lit(True).alias("_known")
    )
    frame = frame.join(known, on=["symbol", "date"], how="left", maintain_order="left").with_columns(
        pl.when(pl.col("_known")).then(pl.col("_kept")).otherwise(pl.lit(seen, dtype=pl.Date)).alias("first_seen")
    ).drop("_kept", "_known")
    diff = diff_rows(store, TABLE, frame)
    corrected = [
        {"symbol": c["symbol"], **{name: c["fields"][name] for name in _AMOUNTS if name in c["fields"]}}
        for c in diff.conflicts if set(_AMOUNTS) & set(c["fields"])
    ]
    if corrected:
        log_event(_audit, "WARNING", "revenue_corrected", f"官方更正 {len(corrected)} 家公司的月營收", rows=len(corrected),
                  table=TABLE, date_min=frame["date"].min(), date_max=frame["date"].max(), changes=corrected)
    return write_audited(store, TABLE, frame), diff


# ---------------------------------------------------------------- 每日工作


class _Checked:
    """`<run_dir>/revenue_state.json`：各市場最後一次成功抓到報表的日期，用來辨認停機後的補抓。"""

    def __init__(self, settings: Settings) -> None:
        self._path = Path(settings.run_dir) / "revenue_state.json"
        self._days = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}

    def last(self, market: str) -> date | None:
        found = self._days.get(market)
        return date.fromisoformat(found) if found else None

    def save(self, market: str, day: date) -> None:
        self._days[market] = day.isoformat()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        staged = self._path.with_name(f"{self._path.name}.tmp.{os.getpid()}")
        staged.write_text(json.dumps(self._days), encoding="utf-8")
        os.replace(staged, self._path)


def _seen(ctx: JobContext, last: date | None, due: date) -> date | None:
    """新出現的公司要記哪一天。期限日之後且前一個交易日沒有抓成功時，不知道實際是哪天出現的 → 空值。"""
    today = ctx.clock().date()
    if today <= due:
        return today
    previous = today - timedelta(days=1)
    while not _is_session(ctx.store, previous):
        previous -= timedelta(days=1)
    return today if last is not None and last >= previous else None


def monthly_revenue(ctx: JobContext) -> JobResult:
    """抓 `trade_date` 前一個月的上市、上櫃報表並寫入。

    期限日之後家數仍少於前一個月的 `RATIO` 倍時，已抓到的照樣寫入，再以 `UpstreamNotReady` 收場（截止前重試，之後告警）。
    """
    month = previous_month(ctx.trade_date)
    due = due_date(ctx.store, month)
    checked = _Checked(ctx.settings)
    rows: dict[str, int] = {}
    changed: set[str] = set()
    short = []
    for market in MARKETS:
        frame = report.parse(report.fetch(ctx.official, month, market).body, month, market)
        count = 0 if frame is None else frame.height
        rows[market] = count
        if frame is not None:
            if problems := check_revenue(frame, month):
                path = ctx.store.write_quarantine(TABLE, frame, ctx.run_id)
                message = f"{TABLE}／{market} 未通過品質閘門：{'；'.join(problems)}"
                log_event(_gate, "ERROR", "gate_failed", message, error_type="quality_gate", trade_date=ctx.trade_date,
                          rows=count, table=TABLE, market=market, problems=problems, quarantine=path)
                raise QualityGateFailed(message)
            _, diff = write_revenue(ctx.store, frame, _seen(ctx, checked.last(market), due))
            changed |= diff.changed_ids
        checked.save(market, ctx.clock().date())
        baseline = rows_of(ctx.store, market, previous_month(month))
        if ctx.trade_date > due and count < baseline * RATIO:
            short.append(f"{_LABELS[market]} {count} 家，前一個月 {baseline} 家")
    if short:
        raise UpstreamNotReady(f"{month:%Y-%m} 營收已過申報期限（{due}），家數仍不足：{'；'.join(short)}")
    return JobResult(
        rows=sum(rows.values()), changed_symbols=frozenset(changed),
        detail={"month": f"{month:%Y-%m}", "due": due.isoformat(), "rows": rows},
    )
