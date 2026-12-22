"""`corporate` 工作：除權息、減資、面額變更與 ETF 分割 → `adj_event`。

同一標的同一 ex_date 只能有一筆事件（`contracts/tools/adjust_ref.py`），合併規則見 `merge_same_day`。

已知限制：官方端點有查詢起點（上市減資 2011 年起、上櫃減資 2013 年起，見 `coverage_gaps`），
更早的事件查不到，不代表沒有發生。本工作只新增與更新，不刪除：正本有、官方表卻已消失的事件
（撤銷或改期）會記 `event_missing_upstream` 警告並列在 `detail`，由人判斷。
"""

from __future__ import annotations

import math
from datetime import date

import polars as pl

from kstock.adapters.official import OfficialClient
from kstock.adapters.official_corporate import ENDPOINTS, EventEndpoint
from kstock.ingest.job import JobContext, JobResult
from kstock.models.schema import TABLE_DTYPES, empty_dataframe
from kstock.obs import UpstreamSchemaChanged, get_logger, log_event
from kstock.storage.stats import WriteStats

_log = get_logger("ingest", "corporate")
_audit = get_logger("audit", "ingest")

_TABLE = "adj_event"
# 同日多筆時誰提供前收與 kind：減資、分割的前收是停牌前的實際收盤價
_PRECEDENCE = {"capital_reduction": 0, "split": 1}


def coverage_gaps(start: date, end: date) -> list[str]:
    """查詢區間早於端點起點的部分；這些期間的事件不在結果裡。"""
    return [
        f"{e.source} {e.name}：{e.available_from} 以前查不到（請求 {start} ～ {end}）"
        for e in ENDPOINTS.values()
        if e.available_from and start < e.available_from
    ]


def merge_same_day(events: pl.DataFrame) -> pl.DataFrame:
    """把同 (symbol, ex_date) 的多列併成一筆，回傳依鍵排序的 `adj_event` 表。

    - 前收與參考價完全相同的列視為同一事件被重複列舉，只算一次。
    - 主列取減資，其次分割／面額變更，再其次輸入順序的第一列；`prev_close`、`source` 用主列的。
    - `ref_price = prev_close × Π(各列 ref_price / prev_close)`。分列的現金與股票股利（同一前收）
      與鏈式計算（後一列的前收＝前一列的參考價）都得到正確的合併比例。
    - kind：主列是減資或分割就沿用；同時有現金與股票 → cash_and_stock；只有一種 → 該種；其餘 other。
    """
    groups: dict[tuple[str, date], list[dict]] = {}
    for row in events.iter_rows(named=True):
        groups.setdefault((row["symbol"], row["ex_date"]), []).append(row)
    merged = [_merge(groups[key]) for key in sorted(groups)]
    return pl.DataFrame(merged, schema=TABLE_DTYPES[_TABLE]) if merged else empty_dataframe(_TABLE)


def _merge(rows: list[dict]) -> dict:
    ranked = sorted(rows, key=lambda r: _PRECEDENCE.get(r["kind"], len(_PRECEDENCE)))
    unique: dict[tuple[float, float], dict] = {}
    for row in ranked:
        unique.setdefault((row["prev_close"], row["ref_price"]), row)
    parts = list(unique.values())
    primary = parts[0]
    if len(parts) == 1:
        return primary
    ratio = math.prod(r["ref_price"] / r["prev_close"] for r in parts)
    kinds = {r["kind"] for r in parts}
    if primary["kind"] in _PRECEDENCE:
        kind = primary["kind"]
    elif "cash_and_stock" in kinds or {"cash_dividend", "stock_dividend"} <= kinds:
        kind = "cash_and_stock"
    else:
        kind = kinds.pop() if len(kinds) == 1 else "other"
    log_event(
        _log, "INFO", "events_merged", f"同日 {len(parts)} 筆事件合併",
        symbol=primary["symbol"], ex_date=str(primary["ex_date"]), kinds=[r["kind"] for r in parts],
    )
    return {**primary, "ref_price": primary["prev_close"] * ratio, "kind": kind}


def fetch_events(official: OfficialClient, start: date, end: date) -> pl.DataFrame:
    """抓 [start, end] 的全部事件（上市＋上櫃），回傳已合併、宇宙篩選後的 `adj_event` 表。

    起點限制：除權息上市 2003-05-05、上櫃 2008-01-01；減資上市 2011-01-01、上櫃 2013-01-01。
    查詢區間更早的部分不會出現在結果裡，每個受影響的端點記一筆 `coverage_gap` 警告
    （同樣的清單可用 `coverage_gaps` 取得）。官方表含已算出參考價的未來事件，一併收錄。

    任一端點失敗即 raise（`kstock.obs` 分類例外），不回傳部分結果。
    """
    if start > end:
        raise ValueError(f"起日 {start} 晚於迄日 {end}")
    for gap in coverage_gaps(start, end):
        log_event(_log, "WARNING", "coverage_gap", gap)
    rows: list[dict] = []
    for endpoint in ENDPOINTS.values():
        since = max(start, endpoint.available_from or start)
        if since <= end:
            rows += _fetch_one(official, endpoint, since, end)
    return merge_same_day(pl.DataFrame(rows, schema=TABLE_DTYPES[_TABLE]))


def _fetch_one(official: OfficialClient, endpoint: EventEndpoint, start: date, end: date) -> list[dict]:
    payload = official.get_json(endpoint.source, endpoint.name, endpoint.url, endpoint.params(start, end))
    parsed = endpoint.parse(payload)
    if outside := [e["ex_date"] for e in parsed.events if not start <= e["ex_date"] <= end]:
        raise UpstreamSchemaChanged(
            f"{endpoint.source} {endpoint.name} 回了查詢區間 {start} ～ {end} 以外的 {len(outside)} 列"
        )
    if parsed.skipped:
        log_event(
            _log, "WARNING", "event_without_price", f"{endpoint.name} 有 {len(parsed.skipped)} 列缺參考價，未收",
            source=endpoint.source, rows=len(parsed.skipped),
            symbols=[f"{symbol}@{day}" for symbol, day in parsed.skipped[:20]],
        )
    if parsed.revised:
        log_event(
            _log, "WARNING", "event_listed_twice",
            f"{endpoint.name} 有 {len(parsed.revised)} 件事件重複列舉且數值不同，各只收一列",
            source=endpoint.source, rows=len(parsed.revised),
            symbols=[f"{symbol}@{day}" for symbol, day in parsed.revised[:20]],
        )
    log_event(
        _log, "INFO", "fetch_done", f"{endpoint.name} 解析完成",
        source=endpoint.source, rows=len(parsed.events), excluded=parsed.excluded,
    )
    return parsed.events


def corporate(ctx: JobContext) -> JobResult:
    """抓 `trade_date` 所在年度的事件並寫入；`changed_symbols` 是有新增或更新事件的代碼。"""
    start, end = date(ctx.trade_date.year, 1, 1), date(ctx.trade_date.year, 12, 31)
    events = fetch_events(ctx.official, start, end)
    existing = ctx.store.read_normalized(_TABLE, start_date=start.isoformat(), end_date=end.isoformat())
    changed = events.join(existing, on=events.columns, how="anti")
    missing = existing.join(events, on=["symbol", "ex_date"], how="anti")
    if missing.height:
        log_event(
            _log, "WARNING", "event_missing_upstream", f"{missing.height} 筆事件已不在官方表（撤銷或改期？）",
            error_type="data_conflict", symbols=[f"{s}@{d}" for s, d in missing.select("symbol", "ex_date").rows()[:20]],
        )
    stats = _write_events(ctx, events)
    return JobResult(
        rows=events.height,
        changed_symbols=frozenset(changed["symbol"].to_list()),
        detail={"new_events": stats.added, "updated_events": stats.updated, "missing_upstream": missing.height,
                "coverage_gaps": coverage_gaps(start, end)},
    )


def _write_events(ctx: JobContext, events: pl.DataFrame) -> WriteStats:
    """寫正本並記 audit（合併 WP-A2 後改用 `ingest.audit.write_audited`）。"""
    stats = ctx.store.write_normalized(_TABLE, events)
    log_event(
        _audit, "INFO", "adj_event_written", "adj_event 寫入完成",
        rows=stats.added + stats.updated, table=_TABLE, added=stats.added, updated=stats.updated,
        unchanged=stats.unchanged, blocked=stats.blocked,
        files=[{"path": str(p.path), "sha256_before": p.sha256_before, "sha256_after": p.sha256_after}
               for p in stats.partitions],
    )
    return stats
