"""`intraday_bars` 工作：盤中留檔 → 15 分K，與官方日K 核對後入庫。

連鎖在 `prices` 之後。補跑時連鎖工作只跑一次，所以每次都處理全部還沒入庫的留檔（未壓縮的
`.jsonl`），入庫後壓縮；`ctx.trade_date` 即使壓過也重做，可用 `ops rerun` 重跑。

核對（當日彙總 vs 官方日K，原始價）：

- 從開盤看到收盤、中間沒有缺漏的檔日：開高低收必須全部相同。
- 有缺漏的檔日：高低不得超出官方範圍；看到開盤／收盤的，開盤價／收盤價必須相同。
- 不符的檔日整天不入正本，差異寫進 `<data_dir>/quality/intraday-YYYY-MM-DD.json`。
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

import polars as pl

from kstock.ingest.audit import read_between, write_audited
from kstock.ingest.job import JobContext, JobResult
from kstock.live import journal
from kstock.live.bars import Bar, DayBook
from kstock.live.session import bar_starts
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import get_logger, log_event

SOURCE = "mis"
MATCH_TARGET = 0.95  # 計畫 2026-12-23 驗收門檻
_PRICES = ("open", "high", "low", "close")
_log = get_logger("quality", "intraday")


def intraday_bars(ctx: JobContext) -> JobResult:
    rows, changed, days = 0, set(), []
    for day in _pending(ctx):
        official = {r["symbol"]: r for r in read_between(ctx.store, "daily", day, day).drop_nulls("close").to_dicts()}
        if not official:
            log_event(_log, "INFO", "intraday_waiting", f"{day} 還沒有官方日K，留檔保留到下次", trade_date=day)
            continue
        restored = journal.restore(ctx.settings, day)
        frame, report = settle(restored.book, official)
        write_audited(ctx, "bars_15m", frame)
        _save_report(ctx, day, report | _polling(restored))
        journal.compress(ctx.settings, day)
        rows += frame.height
        changed |= set(frame["symbol"].unique())
        days.append(day.isoformat())
        whole, matched = report["whole_days"], report["whole_matched"]
        poor = whole > 0 and matched < whole * MATCH_TARGET
        log_event(
            _log, "WARNING" if poor or report["rejected"] else "INFO", "intraday_settled",
            f"{day} 15 分K：{report['stored']} 檔入庫、{len(report['rejected'])} 檔與官方日K 不符；"
            f"全程無缺漏 {whole} 檔中 {matched} 檔相符" + ("，低於 95%" if poor else ""),
            source=SOURCE, rows=frame.height, trade_date=day, broken_lines=restored.broken_lines,
        )
    return JobResult(rows=rows, changed_symbols=frozenset(changed), detail={"days": days})


def _pending(ctx: JobContext) -> Iterator[date]:
    days = {date.fromisoformat(p.name.removesuffix(".jsonl")) for p in journal.folder(ctx.settings).glob("????-??-??.jsonl")}
    if journal.exists(ctx.settings, ctx.trade_date):
        days.add(ctx.trade_date)
    return iter(sorted(d for d in days if d <= ctx.trade_date))


def settle(book: DayBook, official: dict[str, dict]) -> tuple[pl.DataFrame, dict]:
    """回傳（可入庫的列, 報告）。官方當日無成交或查無的標的不入庫。"""
    records, rejected, stored, whole, matched, unknown = [], [], 0, 0, 0, []
    for symbol in sorted(book.symbols):
        bars = book.bars(symbol, final=True)
        if not bars:
            continue
        row = official.get(symbol)
        if row is None:
            unknown.append(symbol)
            continue
        complete = book.whole_day(symbol)
        problems = compare(bars, row, whole=complete, day=book.day)
        whole += complete
        matched += complete and not problems
        if problems:
            rejected.append({"symbol": symbol, "whole_day": complete, "fields": problems})
            continue
        stored += 1
        records += [
            {
                "symbol": symbol, "market": row["market"], "date": bar.time,
                "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close,
                "volume_shares": bar.volume_shares, "turnover_twd": None, "complete": bar.complete, "source": SOURCE,
            }
            for bar in bars
        ]
    report = {
        "stored": stored, "whole_days": whole, "whole_matched": matched, "rejected": rejected, "not_in_daily": unknown,
        "bars": len(records), "incomplete_bars": sum(not r["complete"] for r in records),
    }
    return pl.DataFrame(records, schema=TABLE_DTYPES["bars_15m"]), report


def compare(bars: list[Bar], official: dict, *, whole: bool, day: date) -> dict[str, dict]:
    """不符的欄位 → {intraday, official}；空 dict 代表通過。"""
    starts = bar_starts(day)
    total = {
        "open": bars[0].open, "high": max(b.high for b in bars), "low": min(b.low for b in bars), "close": bars[-1].close,
    }
    if whole:
        wrong = [c for c in _PRICES if total[c] != official[c]]
    else:
        wrong = [c for c, out in (("high", total["high"] > official["high"]), ("low", total["low"] < official["low"])) if out]
        if bars[0].time == starts[0] and bars[0].complete and total["open"] != official["open"]:
            wrong.append("open")
        if bars[-1].time == starts[-1] and bars[-1].complete and total["close"] != official["close"]:
            wrong.append("close")
    return {c: {"intraday": total[c], "official": official[c]} for c in wrong}


def _polling(restored: journal.Restored) -> dict:
    """當天查詢的情形：次數、失敗分類、收到時落後幾秒、每批幾檔、新焦點等了幾秒。"""
    return {
        "requests": restored.requests, "failures": restored.failures, "failure_kinds": dict(restored.failure_kinds),
        "delay_s": _spread(restored.delays), "batch_symbols": _spread(restored.batches), "focus_wait_s": _spread(restored.focus_waits),
    }


def _spread(numbers: Sequence[float]) -> dict[str, float | None]:
    """中位數與 95 百分位；沒有資料時為 None。"""
    values = pl.Series(numbers, dtype=pl.Float64, strict=False)
    return {"median": values.median(), "p95": values.quantile(0.95, "nearest")}


def _save_report(ctx: JobContext, day: date, report: dict) -> None:
    path = Path(ctx.settings.data_dir) / "quality" / f"intraday-{day.isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    body = {"trade_date": day.isoformat(), "run_id": ctx.run_id, **report}
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
