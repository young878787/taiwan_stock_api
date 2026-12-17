"""增量更新：把 daily / institutional / margin 從各檔最新日補到今天。

與 ``kstock.backfill`` 的差異：backfill 以 (symbol, 年) 是否存在決定跳過，
無法補「當年已有資料但停在中途」的缺口；本模組以各檔 **既有最大日期 + 1** 為起點，
重跑冪等（同 (symbol, date) keep=last），額度耗盡時中止，重跑即從斷點續補。

用法::

    uv run python -m kstock.update                      # 300 檔 × 3 表，補到今天
    uv run python -m kstock.update --tables daily       # 只補日K
    uv run python -m kstock.update --dry-run            # 只列各表待補檔數
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta

import polars as pl

from kstock.adapters.finmind import FinMindAdapter
from kstock.backfill import (
    DEFAULT_TABLES,
    DEFAULT_UNIVERSE,
    BackfillStats,
    QuotaExceededError,
    _clean_error,
    backfill_symbol_year,
    load_universe_symbols,
)
from kstock.config.settings import settings
from kstock.storage.parquet import ParquetStore


def latest_dates(store: ParquetStore, table: str) -> dict[str, date]:
    """各 symbol 在 normalized 表中的最大日期。"""
    files = store.normalized_files(table)
    if not files:
        return {}
    df = pl.read_parquet(files, columns=["symbol", "date"]).group_by("symbol").agg(pl.col("date").max())
    return dict(zip(df["symbol"], df["date"]))


def pending_ranges(
    symbols: list[str], last: dict[str, date], end: date
) -> list[tuple[str, str, str]]:
    """回傳 [(symbol, start, end)]；無既有資料的 symbol 不處理（屬 backfill 範圍）。"""
    out = []
    for sym in symbols:
        if sym not in last:
            continue
        start = last[sym] + timedelta(days=1)
        if start <= end:
            out.append((sym, start.isoformat(), end.isoformat()))
    return out


def run_update(
    symbols: list[str],
    tables: tuple[str, ...] = DEFAULT_TABLES,
    end: date | None = None,
    sleep_seconds: float = 0.5,
    write_raw: bool = False,
    dry_run: bool = False,
    adapter: FinMindAdapter | None = None,
    store: ParquetStore | None = None,
) -> BackfillStats:
    store = store or ParquetStore()
    end = end or date.today()
    stats = BackfillStats()
    plans = {t: pending_ranges(symbols, latest_dates(store, t), end) for t in tables}
    if dry_run:
        for t, p in plans.items():
            print(f"[dry-run] {t}: 待補 {len(p)} 檔" + (f"，起點最早 {min(r[1] for r in p)}" if p else ""))
        return stats
    adapter = adapter or FinMindAdapter()
    total = sum(len(p) for p in plans.values())
    done = 0
    for table in tables:
        for symbol, start, stop in plans[table]:
            done += 1
            try:
                n = backfill_symbol_year(adapter, store, table, symbol, start, stop, write_raw, stats)
                if done % 50 == 0 or n > 0:
                    print(f"  [{done}/{total}] {table} {symbol} {start}~{stop}: {n} 列", flush=True)
            except QuotaExceededError as e:
                stats.failures.append((table, symbol, start[:4]))
                print(f"\n[中止] {e}\n已完成 {done}/{total}，重跑本指令即從斷點續補。", flush=True)
                return stats
            except Exception as e:  # 單點失敗不中斷整體
                stats.failures.append((table, symbol, start[:4]))
                print(f"  [{done}/{total}] {table} {symbol}: 失敗（{_clean_error(e)}）", flush=True)
            if sleep_seconds > 0:
                time.sleep(sleep_seconds)
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kstock.update", description="增量補齊 daily/institutional/margin 到今天")
    parser.add_argument("--symbols", default=None, help=f"逗號分隔代碼（預設讀 data/universe/{DEFAULT_UNIVERSE}）")
    parser.add_argument("--tables", default=",".join(DEFAULT_TABLES))
    parser.add_argument("--end", default=None, help="終點 YYYY-MM-DD（預設今天）")
    parser.add_argument("--sleep", type=float, default=0.5)
    parser.add_argument("--write-raw", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    ns = parser.parse_args(argv)

    tables = tuple(t.strip() for t in ns.tables.split(",") if t.strip())
    unknown = [t for t in tables if t not in DEFAULT_TABLES]
    if unknown:
        print(f"不支援的資料表：{unknown}", file=sys.stderr)
        return 1
    if ns.symbols:
        symbols = [s.strip() for s in ns.symbols.split(",") if s.strip()]
    else:
        universe = settings.data_dir / "universe" / DEFAULT_UNIVERSE
        if not universe.exists():
            print(f"找不到宇宙檔：{universe}", file=sys.stderr)
            return 1
        symbols = load_universe_symbols(universe)
    end = date.fromisoformat(ns.end) if ns.end else None
    stats = run_update(symbols, tables, end, ns.sleep, ns.write_raw, ns.dry_run)
    print(stats)
    return 1 if stats.failures else 0


if __name__ == "__main__":
    sys.exit(main())
