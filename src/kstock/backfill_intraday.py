"""15 分K 歷史回補（選配，來源 Fugle，需在 `.env` 填 `FUGLE_API_KEY`）。

    uv run python -m kstock.backfill_intraday --dry-run          # 只看要補哪些、幾次請求
    uv run python -m kstock.backfill_intraday                    # 自選股＋市值前段，合計最多 100 檔
    uv run python -m kstock.backfill_intraday --symbols 2330,2317

- 會寫正本，全程持有 collector 鎖：daemon 在跑時直接結束，請先停 daemon（避開平日 14:30～22:00）。
- 逐檔逐年抓，做完的記在 `<run_dir>/backfill_intraday.json`；中斷後重跑同一指令即接續。
- 每個檔日先與庫內官方日K 比開高低收：不同的整天不寫，還沒有官方日K 的留到下次。
- 同一根以 Fugle 為準，蓋過盤中自行收錄的（`models/schema.py` 的 `SOURCE_PRIORITY`）。只供看盤，不得用於回測。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from kstock.adapters.intraday.fugle import FIRST_DAY, FugleClient, InvalidKey
from kstock.config.settings import Settings, settings as default_settings
from kstock.ingest.audit import read_between, write_audited
from kstock.ingest.lock import LockBusy, collector_lock
from kstock.live.universe import markets, ranked_symbols
from kstock.obs import NetworkError, RateLimited, UpstreamSchemaChanged, now_taipei, setup_logging, shutdown_logging
from kstock.storage.parquet import ParquetStore
from kstock.userstate import open_user_state

INTERVAL_S = 1.1  # 免費方案每分鐘 60 次
_WAITS_S = {RateLimited: (60.0, 60.0, 60.0), NetworkError: (5.0, 15.0, 45.0)}
MAX_FAILURES = 3  # 連續這麼多段連線失敗就中止，不讓上百檔各自重試
_PRICES = ("open", "high", "low", "close")

Window = tuple[date, date]


@dataclass
class Summary:
    rows: int = 0
    days: int = 0
    mismatched: list[str] = field(default_factory=list)  # 「代碼 日期」
    waiting: int = 0  # 還沒有官方日K 的檔日
    failed: list[str] = field(default_factory=list)


def windows(start: date, end: date) -> list[Window]:
    """逐年切段：官方限制一次須小於 1 年（同一年的 1/1～12/31 可以）。"""
    return [
        (max(start, date(year, 1, 1)), min(end, date(year, 12, 31)))
        for year in range(start.year, end.year + 1)
        if start <= end
    ]


def check(bars: pl.DataFrame, official: pl.DataFrame) -> tuple[pl.DataFrame, list[date], list[date]]:
    """回傳（可以寫入的列, 開高低收與官方不同的日期, 還沒有官方日K 的日期）。"""
    keyed = bars.with_columns(pl.col("date").dt.date().alias("day"))
    totals = keyed.group_by("day").agg(pl.first("open"), pl.max("high"), pl.min("low"), pl.last("close")).sort("day")
    reference = official.drop_nulls("close").select(pl.col("date").alias("day"), *(pl.col(c).alias(f"_{c}") for c in _PRICES))
    joined = totals.join(reference, on="day", how="left")
    known = pl.col("_close").is_not_null()
    same = pl.all_horizontal([(pl.col(c) - pl.col(f"_{c}")).abs() < 1e-6 for c in _PRICES]).fill_null(False)
    good = joined.filter(known & same)["day"]
    return (
        keyed.filter(pl.col("day").is_in(good.implode())).drop("day"),
        joined.filter(known & ~same)["day"].to_list(),
        joined.filter(~known)["day"].to_list(),
    )


class Progress:
    """做完的（代碼, 區間）；每段做完就存檔。"""

    def __init__(self, settings: Settings) -> None:
        self._path = Path(settings.run_dir) / "backfill_intraday.json"
        self._done: dict[str, list[str]] = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}

    @staticmethod
    def _key(window: Window) -> str:
        return f"{window[0]}~{window[1]}"

    def done(self, symbol: str, window: Window) -> bool:
        return self._key(window) in self._done.get(symbol, [])

    def add(self, symbol: str, window: Window) -> None:
        self._done.setdefault(symbol, []).append(self._key(window))
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_name(f".{self._path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self._done, indent=1), encoding="utf-8")
        os.replace(tmp, self._path)


def run(
    settings: Settings,
    client: FugleClient,
    targets: Sequence[tuple[str, str]],
    start: date,
    end: date,
    *,
    sleep: Callable[[float], None] = time.sleep,
    say: Callable[[str], None] = print,
) -> Summary:
    """呼叫端須持有 collector 鎖。單段連線失敗會跳過；連續失敗、限流等不到恢復、金鑰無效則中止。"""
    store, progress, summary = ParquetStore(settings_=settings), Progress(settings), Summary()

    def fetch(symbol: str, market: str, window: Window) -> pl.DataFrame:
        for attempt in range(4):
            sleep(INTERVAL_S)
            try:
                return client.candles(symbol, market, *window)
            except (RateLimited, NetworkError) as exc:
                if attempt == 3:
                    raise
                sleep(_WAITS_S[type(exc)][attempt])
        raise AssertionError("不會到這裡")

    failures = 0
    for index, (symbol, market) in enumerate(targets, 1):
        before = summary.rows
        for window in windows(start, end):
            if progress.done(symbol, window):
                continue
            try:
                bars = fetch(symbol, market, window)
            except NetworkError as exc:
                failures += 1
                if failures == MAX_FAILURES:
                    raise
                summary.failed.append(f"{symbol} {window[0].year}：{exc}")
                continue
            failures = 0
            official = read_between(store, "daily", *window).filter(pl.col("symbol") == symbol)
            accepted, mismatched, waiting = check(bars, official)
            write_audited(store, "bars_15m", accepted)
            summary.rows += accepted.height
            summary.days += accepted["date"].dt.date().n_unique()
            summary.mismatched += [f"{symbol} {day}" for day in mismatched]
            summary.waiting += len(waiting)
            if not waiting:
                progress.add(symbol, window)
        say(f"[{index}/{len(targets)}] {symbol} 新寫入 {summary.rows - before} 根")
    return summary


def default_targets(settings: Settings, today: date) -> list[tuple[str, str]]:
    """自選股在前，市值前段補滿到盤中行情的檔數上限。"""
    listed, limit = markets(settings), settings.live_max_symbols
    watched: list[str] = []
    if Path(settings.app_db_path).exists():
        watched = [s for item in open_user_state(settings.app_db_path).list_watchlists() for s in item.symbols]
    wanted = dict.fromkeys([*watched, *ranked_symbols(settings, today, limit)])
    return [(s, listed[s]) for s in wanted if s in listed][:limit]


def main(argv: list[str] | None = None, *, settings: Settings = default_settings, client: FugleClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kstock.backfill_intraday", description="以 Fugle 回補 15 分K（選配）")
    parser.add_argument("--symbols", help="逗號分隔代碼（預設：自選股＋市值前段，最多 100 檔）")
    parser.add_argument("--start", type=date.fromisoformat, default=FIRST_DAY, help=f"起日（最早 {FIRST_DAY}）")
    parser.add_argument("--end", type=date.fromisoformat, help="迄日（預設昨天）")
    parser.add_argument("--dry-run", action="store_true", help="只列計畫，不連線、不寫檔")
    ns = parser.parse_args(argv)

    today = now_taipei().date()
    start, end = max(ns.start, FIRST_DAY), min(ns.end or today, today - timedelta(days=1))
    if start > end:
        print(f"沒有可補的日期：{start}～{end}", file=sys.stderr)
        return 1
    if ns.symbols:
        listed = markets(settings)
        wanted = [s.strip().upper() for s in ns.symbols.split(",") if s.strip()]
        unknown = [s for s in wanted if s not in listed]
        if unknown:
            print(f"不是目前掛牌的上市櫃標的：{','.join(unknown)}", file=sys.stderr)
            return 1
        targets = [(s, listed[s]) for s in dict.fromkeys(wanted)]
    else:
        targets = default_targets(settings, today)
    if not targets:
        print("沒有標的可補：先完成日K 入庫與服務層重建", file=sys.stderr)
        return 1

    progress = Progress(settings)
    todo = sum(not progress.done(s, w) for s, _ in targets for w in windows(start, end))
    print(f"{len(targets)} 檔、{start}～{end}，還要 {todo} 次請求（每次間隔 {INTERVAL_S} 秒）")
    if ns.dry_run:
        print("、".join(s for s, _ in targets))
        return 0
    if not settings.fugle_api_key:
        print("沒有設定 FUGLE_API_KEY：在專案根目錄 .env 填入金鑰後再執行", file=sys.stderr)
        return 1

    setup_logging(settings, stream=sys.stderr)
    try:
        with collector_lock(settings, wait=False):
            summary = run(settings, client or FugleClient(settings), targets, start, end)
    except LockBusy:
        print("collector 鎖被占用：先停 daemon 再執行", file=sys.stderr)
        return 2
    except (InvalidKey, RateLimited, NetworkError, UpstreamSchemaChanged) as exc:
        print(f"中止：{exc}。已完成的不會重抓，排除後重跑同一指令即可", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已中斷；重跑同一指令即接續", file=sys.stderr)
        return 130
    finally:
        shutdown_logging()

    print(f"完成：{summary.days} 個檔日、{summary.rows} 根")
    if summary.waiting:
        print(f"{summary.waiting} 個檔日還沒有官方日K，沒有寫入；日K 補齊後重跑即可")
    if summary.mismatched:
        print(f"{len(summary.mismatched)} 個檔日與官方日K 不同，沒有寫入：{'、'.join(summary.mismatched[:20])}")
    if summary.failed:
        print("連線失敗（重跑即補）：\n" + "\n".join(summary.failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
