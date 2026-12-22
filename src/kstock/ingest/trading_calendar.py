"""交易日曆入庫，以及「查無資料」時分辨休市與尚未公告。

上市與上櫃的開休市日相同（櫃買中心的交易日跟隨證交所公告的集中市場開休市日期），
`calendar` 表因此以證交所清單同時寫 `TSE`、`OTC` 兩列；沒有另抓櫃買中心清單對照。
清單不含臨時休市（如颱風）：日曆標為交易日而官方查無資料時，一律視為尚未公告。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import NoReturn

import polars as pl

from kstock.adapters.twse import fetch_rwd, parse_holidays
from kstock.ingest.audit import read_between, write_audited
from kstock.ingest.job import JobContext, JobResult
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import HolidayError, UpstreamNotReady
from kstock.storage.parquet import ParquetStore

MARKETS = ("TSE", "OTC")


def refresh_calendar(ctx: JobContext, year: int) -> JobResult:
    """重抓某年度的休市日，寫入該年每一天（週末一律非交易日）。"""
    payload = fetch_rwd(ctx.official, "holidaySchedule", {"date": f"{year}0101"}, ctx.settings.twse_base_url)
    holidays = parse_holidays(payload, year)
    if holidays is None:
        raise UpstreamNotReady(f"{year} 年休市日清單尚未公布")
    records = []
    day = date(year, 1, 1)
    while day.year == year:
        weekend = day.weekday() >= 5
        note = holidays.get(day) or ("週末" if weekend else None)
        records += [
            {"date": day, "is_trading_day": not weekend and day not in holidays, "market": market, "note": note,
             "source": "twse"}
            for market in MARKETS
        ]
        day += timedelta(days=1)
    frame = pl.DataFrame(records, schema=TABLE_DTYPES["calendar"])
    write_audited(ctx, "calendar", frame)
    return JobResult(rows=frame.height, detail={"year": year, "holidays": len(holidays)})


def calendar_says(store: ParquetStore, day: date) -> bool | None:
    """日曆中 `day` 是否為交易日；日曆沒有這天 → None。"""
    rows = read_between(store, "calendar", day, day).filter(pl.col("market") == "TSE")
    return rows["is_trading_day"][0] if rows.height else None


def raise_no_data(ctx: JobContext, what: str, probe: Callable[[], bool]) -> NoReturn:
    """官方查無 `ctx.trade_date` 的資料時，丟出對應的分類例外。

    日曆說休市（或日曆沒有這天而它是週末）→ `HolidayError`。
    日曆沒有這天、又是過去日期時，庫內沒有當天價量且另一市場的表（`probe`）也是空的
    → 多張表皆空，視為休市；其餘一律 `UpstreamNotReady`。
    """
    day = ctx.trade_date
    known = calendar_says(ctx.store, day)
    if known is False or (known is None and day.weekday() >= 5):
        raise HolidayError(f"{day} 休市（查無{what}）")
    if known is None and day < ctx.clock().date() and read_between(ctx.store, "daily", day, day).height == 0:
        failing = ctx.official.last
        empty = not probe()
        ctx.official.last = failing  # 現場回應保留原本查無資料的那一個
        if empty:
            raise HolidayError(f"{day} 多張官方表皆無資料，視為休市")
    raise UpstreamNotReady(f"{day} 的{what}尚未公布")
