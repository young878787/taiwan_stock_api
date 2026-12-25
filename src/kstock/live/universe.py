"""盤中查詢名單：正在看的 → 自選股 → 今天看過的 → 市值前段補滿，合計不超過上限。

名單由所有使用者共用，請求數不隨人數增加；自選股輪流從每個人各取一檔，長清單不會占滿名額。
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import polars as pl

from kstock.adapters.intraday.mis import MAX_BATCH
from kstock.config.settings import Settings
from kstock.ingest.audit import read_between
from kstock.ingest.trading_calendar import calendar_says
from kstock.obs import get_logger, log_event
from kstock.serving import load_symbols
from kstock.storage.parquet import ParquetStore
from kstock.universe.market_cap import NoUsableSnapshot, rank_market_cap

# 市值快照比這更舊就不採用：名單會混入早已下市的公司
MAX_SNAPSHOT_AGE = timedelta(days=60)
_LOOKBACK = timedelta(days=30)
_log = get_logger("api", "live")

Target = tuple[str, str]  # (代碼, 市場)


@dataclass(frozen=True)
class Plan:
    priority: tuple[Target, ...]  # 正在看的與自選股，最多一批
    fill: tuple[tuple[Target, ...], ...]  # 其餘，每次輪一批


def markets(settings: Settings) -> dict[str, str]:
    """目前掛牌的上市櫃標的 → 市場。"""
    listing = load_symbols(settings.serve_dir)
    if listing is None:
        return {}
    return {
        s["symbol"]: s["market"] for s in listing["symbols"] if s["status"] != "delisted" and s["market"] in ("TSE", "OTC")
    }


def take_turns(lists: Iterable[Sequence[str]], listed: Mapping[str, str]) -> list[str]:
    """每份清單輪流取一檔；沒掛牌的先剔除，已被別人取走的不占這一輪。"""
    waiting = [deque(s for s in symbols if s in listed) for symbols in lists]
    taken: dict[str, None] = {}
    while waiting := [queue for queue in waiting if queue]:
        for queue in waiting:
            while queue and queue[0] in taken:
                queue.popleft()
            if queue:
                taken[queue.popleft()] = None
    return list(taken)


def make_plan(
    listed: Mapping[str, str], focus: Iterable[str], watched: Iterable[Sequence[str]], seen: Iterable[str], ranked: Sequence[str],
    limit: int,
) -> Plan:
    """`watched` 是每位使用者各自的自選股。"""
    urgent = [s for s in dict.fromkeys([*focus, *take_turns(watched, listed)]) if s in listed][:limit]
    rest = [s for s in dict.fromkeys([*urgent, *seen, *ranked]) if s in listed][:limit]
    first = urgent[:MAX_BATCH]
    others = [(s, listed[s]) for s in rest if s not in set(first)]
    batches = tuple(tuple(others[i : i + MAX_BATCH]) for i in range(0, len(others), MAX_BATCH))
    return Plan(tuple((s, listed[s]) for s in first), batches)


def ranked_symbols(settings: Settings, today: date, limit: int) -> list[str]:
    """市值前 `limit` 名；快照不可用或太舊時，改用最近一個交易日的成交金額排名。"""
    store = ParquetStore(settings_=settings)
    try:
        ranking = rank_market_cap(store, today, limit=limit)
        if today - ranking.as_of <= MAX_SNAPSHOT_AGE:
            return ranking.items["symbol"].to_list()
        reason = f"最近的市值快照是 {ranking.as_of}"
    except NoUsableSnapshot as exc:
        reason = str(exc)
    recent = read_between(store, "daily", today - _LOOKBACK, today)
    if recent.is_empty():
        log_event(_log, "WARNING", "live_fill_unavailable", f"{reason}，也沒有近期日K，不補滿")
        return []
    last = recent["date"].max()
    log_event(_log, "WARNING", "live_fill_by_turnover", f"{reason}，改用 {last} 成交金額前 {limit} 名補滿")
    common = recent.filter((pl.col("date") == last) & pl.col("symbol").str.contains(r"^[1-9]\d{3}$"))
    return common.sort(["turnover_twd", "symbol"], descending=[True, False], nulls_last=True).head(limit)["symbol"].to_list()


def is_trading_day(store: ParquetStore, day: date) -> bool:
    """日曆沒有這天時，平日視為交易日（多查幾次，不會漏掉一天）。"""
    known = calendar_says(store, day)
    return day.weekday() < 5 if known is None else known


def previous_closes(settings: Settings, today: date) -> dict[str, float]:
    """前一個交易日的官方收盤；庫內還沒有那一天的標的不列。"""
    store = ParquetStore(settings_=settings)
    day = today - timedelta(days=1)
    while not is_trading_day(store, day) and today - day < _LOOKBACK:
        day -= timedelta(days=1)
    rows = read_between(store, "daily", day, day).drop_nulls("close")
    return dict(zip(rows["symbol"].to_list(), rows["close"].to_list(), strict=True))
