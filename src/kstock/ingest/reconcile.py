"""`cross_check`：次一交易日重抓官方表覆寫更正，再以 FinMind 抽樣校驗。

`ctx.trade_date` 是**被校驗的資料日**（不是執行日）。官方更正會覆寫正本；FinMind 只用來比對、
不寫入。逐筆差異寫到 `<data_dir>/quality/cross_check-YYYY-MM-DD.json`。
FinMind 按代碼逐檔查詢（免費方案的額度有限），只抽成交金額最高的 `sample` 檔。
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import date
from pathlib import Path

import httpx
import polars as pl

from kstock.adapters.finmind import FinMindAdapter
from kstock.ingest.audit import read_between
from kstock.ingest.chips import tpex_institutional, tpex_margin, twse_institutional, twse_margin
from kstock.ingest.daily_prices import tpex_quotes, twse_quotes
from kstock.ingest.gate import commit
from kstock.ingest.job import IngestState, JobContext, JobResult
from kstock.ingest.trading_calendar import raise_no_data
from kstock.obs import UpstreamNotReady, get_logger, log_event

SAMPLE = 50
FOREIGN_BLOCK = "foreign_buy_sell_equal_increase"  # FinMind 外資買賣未計鉅額：買、賣等量少計
_SOURCES = (
    ("daily", "TSE", "上市行情", twse_quotes),
    ("daily", "OTC", "上櫃行情", tpex_quotes),
    ("institutional", "TSE", "上市三大法人", twse_institutional),
    ("institutional", "OTC", "上櫃三大法人", tpex_institutional),
    ("margin", "TSE", "上市融資融券", twse_margin),
    ("margin", "OTC", "上櫃融資融券", tpex_margin),
)
_FINMIND_GETTERS = {"daily": "get_daily_bars", "institutional": "get_institutional", "margin": "get_margin"}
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


def _top_symbols(ctx: JobContext, sample: int) -> list[str]:
    daily = read_between(ctx.store, "daily", ctx.trade_date, ctx.trade_date)
    ranked = daily.sort(["turnover_twd", "symbol"], descending=[True, False], nulls_last=True)
    return ranked["symbol"].head(sample).to_list()


def _category(table: str, fields: dict) -> str:
    if table == "institutional" and set(fields) == {"foreign_buy", "foreign_sell"}:
        buy, sell = (fields[c]["official"] - fields[c]["finmind"] for c in ("foreign_buy", "foreign_sell"))
        if buy == sell > 0:
            return FOREIGN_BLOCK
    return "other"


def _compare_symbol(adapter, table: str, official: dict, day: date) -> dict | None:
    """單檔單表比對；FinMind 沒有當天資料 → None。"""
    frame = getattr(adapter, _FINMIND_GETTERS[table])(official["symbol"], str(day), str(day))
    rows = frame.filter(pl.col("date") == day).to_dicts()
    if not rows:
        return None
    return {
        c: {"official": official[c], "finmind": rows[0][c]}
        for c in official
        if c not in ("symbol", "date", "source", "market") and official[c] != rows[0][c]
    }


def _compare_finmind(ctx: JobContext, adapter, symbols: list[str]) -> dict:
    """比對 FinMind；抓不到（限流、斷線、格式異常）就停止比對，不讓工作失敗。"""
    day = ctx.trade_date
    result = {"status": "compared", "symbols": len(symbols), "missing": 0, "diffs": []}
    official = {
        table: {r["symbol"]: r for r in read_between(ctx.store, table, day, day).to_dicts()}
        for table in _FINMIND_GETTERS
    }
    try:
        for symbol in symbols:
            for table, rows in official.items():
                if symbol not in rows:
                    continue
                fields = _compare_symbol(adapter, table, rows[symbol], day)
                if fields is None:
                    result["missing"] += 1
                elif fields:
                    result["diffs"].append(
                        {"table": table, "symbol": symbol, "category": _category(table, fields), "fields": fields}
                    )
    except (httpx.HTTPError, ValueError, pl.exceptions.PolarsError) as exc:
        # 例外訊息含帶 token 的網址，只記類型與狀態碼
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        result["status"] = f"skipped:{f'HTTP {status}' if status else type(exc).__name__}"
        log_event(_log, "WARNING", "finmind_skipped", f"略過 FinMind 比對（{result['status']}）",
                  source="finmind", trade_date=day)
    return result


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def cross_check(
    ctx: JobContext, *, floors: Floors = None, finmind: FinMindAdapter | None = None,
    symbols: list[str] | None = None, sample: int = SAMPLE,
) -> JobResult:
    """校驗 `ctx.trade_date`：官方重抓覆寫 → FinMind 抽樣比對 → 差異報告。"""
    day = ctx.trade_date
    if day >= ctx.clock().date():
        raise UpstreamNotReady(f"{day} 要到次一日才能校驗")
    official = _refetch(ctx, floors)

    if finmind is None and ctx.settings.finmind_token:
        finmind = FinMindAdapter(
            token=ctx.settings.finmind_token, base_url=ctx.settings.finmind_base_url,
            volume_unit=ctx.settings.finmind_volume_unit,
        )
    if finmind is None:
        compared = {"status": "skipped:no_token", "symbols": 0, "missing": 0, "diffs": []}
        log_event(_log, "INFO", "finmind_skipped", "未設定 FinMind token，略過比對", source="finmind", trade_date=day)
    else:
        compared = _compare_finmind(ctx, finmind, symbols or _top_symbols(ctx, sample))

    changed = official.pop("changed")
    path = Path(ctx.settings.data_dir) / "quality" / f"cross_check-{day}.json"
    _write_report(path, {"date": day, "run_id": ctx.run_id, **official, "finmind": compared})
    conflicts, diffs = len(official["official"]), len(compared["diffs"])
    if conflicts or diffs:
        log_event(_log, "WARNING", "data_conflict", f"{day} 官方更正 {conflicts} 筆、與 FinMind 不一致 {diffs} 筆",
                  error_type="data_conflict", trade_date=day, rows=conflicts + diffs, report=path)
    return JobResult(
        rows=conflicts + official["added"],
        changed_symbols=frozenset(changed),
        detail={
            "mismatch": conflicts + diffs,
            "official_conflicts": conflicts,
            "added": official["added"],
            "finmind": compared["status"],
            "finmind_symbols": compared["symbols"],
            "finmind_mismatch": diffs,
            "finmind_foreign_block": sum(d["category"] == FOREIGN_BLOCK for d in compared["diffs"]),
            "report": str(path),
        },
    )
