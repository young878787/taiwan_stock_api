"""把臨時停市日（颱風等）寫進交易日曆。休市日清單不含臨時停市，collector 不會自己知道。

    systemctl --user stop kstock-collector
    .venv/bin/python deploy/mark_closed.py 2026-12-21 --note 颱風停市
    systemctl --user start kstock-collector

`--open` 撤銷（改回交易日）。寫正本要拿 collector 鎖，collector 還在跑時直接拒絕。
週日的 `weekly_refresh` 重抓日曆會蓋掉這裡的標記，之後要再標一次（docs/guides/operations.md §8.1）。
"""

from __future__ import annotations

import argparse
import sys
from datetime import date

import polars as pl

from kstock.config.settings import settings
from kstock.ingest.audit import write_audited
from kstock.ingest.lock import LockBusy, collector_lock
from kstock.ingest.trading_calendar import MARKETS, calendar_says
from kstock.models.schema import TABLE_DTYPES
from kstock.obs import setup_logging, shutdown_logging
from kstock.storage.market import MarketStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把臨時停市日寫進交易日曆")
    parser.add_argument("day", type=date.fromisoformat, help="YYYY-MM-DD")
    parser.add_argument("--note", default="臨時停市")
    parser.add_argument("--open", action="store_true", help="撤銷：改回交易日")
    args = parser.parse_args(argv)
    setup_logging(settings)
    try:
        with collector_lock(settings, wait=False):
            store = MarketStore(settings_=settings)
            # 該年度日曆還沒抓過時不寫：之後補抓整年會把這一筆蓋回交易日
            if calendar_says(store, args.day) is None:
                print(f"交易日曆裡沒有 {args.day}；先讓 prices 工作跑過一次（會抓整年休市日）再執行")
                return 1
            rows = [
                {"date": args.day, "is_trading_day": args.open, "market": market,
                 "note": None if args.open else args.note, "source": "twse"}
                for market in MARKETS
            ]
            stats = write_audited(store, "calendar", pl.DataFrame(rows, schema=TABLE_DTYPES["calendar"]))
    except LockBusy:
        print("collector 鎖被占用：先 systemctl --user stop kstock-collector")
        return 1
    finally:
        shutdown_logging()
    state = "交易日" if args.open else f"休市（{args.note}）"
    print(f"{args.day} → {state}；更新 {stats.updated} 列")
    return 0


if __name__ == "__main__":
    sys.exit(main())
