"""補回官方減資表起點以前的停牌期間價格調整（回測計畫 E1）→ `adj_event`。

官方減資表上市自 2011 年、上櫃自 2013 年才查得到；更早的減資在正本裡只看得到「停牌幾天後價格跳了一大段」。
恢復交易日的官方平盤基準（`adapters.resume_base`）已含減資調整，拿它和停牌前收盤相比就是復權比例。

候選＝普通股、連續缺席至少 1 個交易日後恢復，而且
（1）恢復日早於該市場減資表的起點，或（2）起點之後仍有未解釋的價格跳動。
基準價等於停牌前收盤時沒有事件可補；停牌前後有掛牌無成交的日子，基準會跟著買賣價移動，
落在漲跌幅複合範圍內的差異也不算事件。已有同日事件者不動。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import polars as pl

from kstock.adapters import resume_base
from kstock.adapters.official import OfficialClient
from kstock.adapters.official_corporate import ENDPOINTS
from kstock.ingest.audit import write_audited
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import KstockError, get_logger, log_event
from kstock.quality import price_jumps
from kstock.serving.adjust import backward_factor_frame
from kstock.storage.market import MarketStore

_log = get_logger("ingest", "repair")
_SOURCE = {"TSE": "twse", "OTC": "tpex"}
# 減資後股數會變少；發行股數是月快照，容許同期小額增發的雜訊
_SHRINK = 0.999


@dataclass(frozen=True)
class Candidate:
    symbol: str
    market: str
    prev_date: date  # 停牌前最後一個有成交價的日子
    prev_close: float
    resume: date  # 恢復後第一個有成交價的日子
    close: float
    absent_days: int
    listed_days: int  # 兩個成交價相隔幾個掛牌日
    carried: float  # 停牌期間已知事件的累計比例（參考價／前收）


@dataclass
class RepairReport:
    candidates: int = 0
    requests: int = 0
    events: list[dict] = field(default_factory=list)
    unchanged: int = 0  # 基準價等於停牌前收盤，或差異屬於正常漲跌
    missing: list[str] = field(default_factory=list)  # 官方回應沒有這一檔
    stopped: str | None = None  # 中途停止的原因；已取得的部分照樣寫入


def _coverage_starts() -> dict[str, date]:
    names = {"TSE": "TWTAUU", "OTC": "revivt"}
    return {market: ENDPOINTS[name].available_from for market, name in names.items()}


def find_candidates(store: MarketStore, limits: price_jumps.PriceLimits) -> list[Candidate]:
    columns = ["symbol", "market", "date", "close", "source"]
    parts = [
        pl.scan_parquet(path, hive_partitioning=False)
        .select(columns)
        .filter(price_jumps.is_common(pl.col("symbol")) & price_jumps.OFFICIAL)
        for path in store.normalized_files("daily")
    ]
    if not parts:
        return []
    daily = pl.concat(pl.collect_all(parts), how="vertical_relaxed")
    daily = daily.with_columns(pl.when(pl.col("close") > 0).then(pl.col("close")).alias("close"))
    events = store.read_normalized("adj_event").filter(price_jumps.is_common(pl.col("symbol")))
    rows = backward_factor_frame(daily, events)
    sessions = price_jumps.sessions_of(rows["date"])
    gaps = price_jumps.price_gaps(rows, sessions).with_columns(
        (pl.col("factor").shift(1).over("symbol") / pl.col("factor")).alias("carried")
    )
    jumps = price_jumps.find_jumps(rows, sessions, limits).filter(pl.col("reason") == "limit")
    starts = _coverage_starts()
    early = pl.any_horizontal(
        (pl.col("market") == market) & (pl.col("date") < since) for market, since in starts.items()
    )
    picked = (
        gaps.filter((pl.col("absent_days") >= 1) & (pl.col("segment") == pl.col("_prev_segment")))
        .join(jumps.select("symbol", "date", pl.lit(True).alias("jump")), on=["symbol", "date"], how="left")
        .filter(early | pl.col("jump").fill_null(False))
        .join(events.select("symbol", pl.col("ex_date").alias("date")), on=["symbol", "date"], how="anti")
        .sort("date", "symbol")
    )
    return [
        Candidate(
            r["symbol"], r["market"], r["prev_date"], r["prev_close"], r["date"], r["close"],
            r["absent_days"], r["listed_days"], r["carried"],
        )
        for r in picked.iter_rows(named=True)
    ]


def _event_of(item: Candidate, base: float, limits: price_jumps.PriceLimits, shrunk: bool) -> dict | None:
    prev_close = item.prev_close * item.carried
    ratio = base / prev_close
    # 相隔的掛牌日扣掉恢復日本身，就是基準可能自行移動的天數
    rate = pl.select(limits.rate(pl.lit(item.resume))).item()
    drift = item.listed_days - 1
    if (1 - rate) ** drift - limits.tolerance <= ratio <= (1 + rate) ** drift + limits.tolerance:
        return None
    return {
        "symbol": item.symbol,
        "ex_date": item.resume,
        "prev_close": prev_close,
        "ref_price": base,
        "kind": "capital_reduction" if shrunk and ratio > 1 else "other",
        "source": _SOURCE[item.market],
    }


def _shrunk(store: MarketStore, items: list[Candidate]) -> set[tuple[str, date]]:
    """停牌前後的月快照發行股數變少的 (symbol, resume)。"""
    shares = store.read_normalized("issued_shares", symbols=sorted({c.symbol for c in items}))
    found: set[tuple[str, date]] = set()
    for item in items:
        own = shares.filter(pl.col("symbol") == item.symbol).sort("date")
        before = own.filter(pl.col("date") <= item.prev_date)["shares_issued"]
        after = own.filter(pl.col("date") >= item.resume)["shares_issued"]
        if before.len() and after.len() and after[0] < before[-1] * _SHRINK:
            found.add((item.symbol, item.resume))
    return found


def run(
    store: MarketStore,
    official: OfficialClient,
    limits: price_jumps.PriceLimits,
    *,
    dry_run: bool = False,
    progress: Callable[[str], None] = lambda line: None,
) -> RepairReport:
    """呼叫端要先持有 collector 鎖（dry_run 除外）。任何官方錯誤都停下來，但先寫入已取得的部分。"""
    items = find_candidates(store, limits)
    report = RepairReport(candidates=len(items))
    by_day: dict[tuple[date, str], list[Candidate]] = {}
    for item in items:
        by_day.setdefault((item.resume, item.market), []).append(item)
    # 同市場同一主機；依日期交錯兩個市場，等待時間才會重疊
    queues = {m: [key for key in sorted(by_day) if key[1] == m] for m in _SOURCE}
    order = [queue[i] for i in range(max(map(len, queues.values()), default=0)) for queue in queues.values() if i < len(queue)]
    progress(f"候選 {len(items)} 筆，要查 {len(order)} 個（市場, 日期）")
    if dry_run:
        report.requests = len(order)
        return report
    shrunk = _shrunk(store, items) if items else set()
    for index, (day, market) in enumerate(order, 1):
        try:
            bases = resume_base.parse(resume_base.fetch(official, market, day), market, day)
        except KstockError as exc:
            report.stopped = f"{market} {day}：{exc}"
            log_event(_log, "ERROR", "resume_repair_stopped", report.stopped, error_type=str(exc.error_type))
            break
        report.requests += 1
        for item in by_day[day, market]:
            base = bases.get(item.symbol)
            if base is None:
                report.missing.append(f"{item.symbol} {day.isoformat()}")
                continue
            event = _event_of(item, base, limits, (item.symbol, item.resume) in shrunk)
            if event is None:
                report.unchanged += 1
            else:
                report.events.append(event)
        if index % 20 == 0:
            progress(f"{index}/{len(order)}，已找到 {len(report.events)} 筆事件")
    if report.events:
        write_audited(store, "adj_event", pl.DataFrame(report.events, schema=TABLE_DTYPES["adj_event"]))
    log_event(
        _log, "INFO", "resume_repair_done", f"補回 {len(report.events)} 筆停牌期間的價格調整",
        rows=len(report.events), candidates=report.candidates, unchanged=report.unchanged,
        missing=report.missing[:50], stopped=report.stopped,
    )
    return report
