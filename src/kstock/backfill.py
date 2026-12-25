"""歷史回補 CLI：以證交所／櫃買官方逐日表回補全市場（引擎在 `kstock.backfill_official`）。

操作說明見 docs/guides/backfill.md。沿用舊指令的 `--official` 仍可帶，有沒有帶都一樣。

用法::

    uv run python -m kstock.backfill --dry-run       # 請求量與時間預估，不連網、不寫檔
    uv run python -m kstock.backfill --until 07:50   # 同一指令重下即續傳
    uv run python -m kstock.backfill --status        # 看進度（唯讀）
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date

from kstock import backfill_official
from kstock.backfill_units import DEFAULT_START, MARKETS, TABLES
from kstock.config.settings import settings
from kstock.obs import setup_logging, shutdown_logging


def _csv(value: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _options(ns: argparse.Namespace) -> backfill_official.Options:
    tables, markets = _csv(ns.tables, TABLES), _csv(ns.markets, MARKETS)
    if not tables or set(tables) - set(TABLES):
        raise ValueError(f"--tables 只接受 {','.join(TABLES)}")
    if not markets or set(markets) - set(MARKETS):
        raise ValueError(f"--markets 只接受 {','.join(MARKETS)}")
    if ns.until and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", ns.until):
        raise ValueError("--until 格式為 HH:MM")
    if ns.max_requests is not None and ns.max_requests <= 0:
        raise ValueError("--max-requests 必須大於 0")
    return backfill_official.Options(
        start=date.fromisoformat(ns.start) if ns.start else DEFAULT_START,
        end=date.fromisoformat(ns.end) if ns.end else None,
        tables=tables, markets=markets, max_requests=ns.max_requests, until=ns.until,
        refetch=ns.refetch, dry_run=ns.dry_run,
    )


def _run(ns: argparse.Namespace) -> int:
    if ns.status:
        print("\n".join(backfill_official.status_lines(settings)))
        return 0
    try:
        options = _options(ns)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    if options.dry_run:  # dry-run 連日誌檔都不寫
        if ns.accept_quarantine:
            print("--accept-quarantine 會寫入正本，不能與 --dry-run 併用", file=sys.stderr)
            return 1
        return backfill_official.run_official(options, settings=settings)
    setup_logging(settings, stream=sys.stderr)  # 進度走 stdout，結構化日誌走 stderr 與 data/logs/
    try:
        if ns.accept_quarantine:
            return backfill_official.accept_quarantine(ns.accept_quarantine, settings=settings)
        return backfill_official.run_official(options, settings=settings)
    finally:
        shutdown_logging()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kstock.backfill", description="以證交所／櫃買官方逐日表回補全市場歷史資料（可續傳）", allow_abbrev=False
    )
    parser.add_argument("--official", action="store_true", help="相容舊指令；現在只有官方模式，可省略")
    parser.add_argument("--start", default=None, help=f"回補起點 YYYY-MM-DD（預設 {DEFAULT_START}）")
    parser.add_argument("--end", default=None, help="回補終點 YYYY-MM-DD（預設昨天）")
    parser.add_argument("--tables", default=None, help=f"逗號分隔資料表（預設 {','.join(TABLES)}）")
    parser.add_argument("--markets", default=None, help=f"逗號分隔市場（預設 {','.join(MARKETS)}）")
    parser.add_argument("--max-requests", type=int, default=None, help="本次最多發幾個請求")
    parser.add_argument("--until", default=None, help="到台北時間 HH:MM 停止")
    parser.add_argument("--refetch", action="store_true", help="範圍內已完成的單位也重抓")
    parser.add_argument("--dry-run", action="store_true", help="只列計畫不發請求")
    parser.add_argument("--status", action="store_true", help="看 checkpoint 進度（唯讀）")
    parser.add_argument(
        "--accept-quarantine", action="append", metavar="日期|表:市場:日期", help="人工放行隔離批次（可重複）"
    )
    return _run(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
