"""每日台股新聞日報 CLI：

    uv run python -m kstock.news --date 2026-12-23
    uv run python -m kstock.news --date 2026-12-23 --source yahoo --dry-run

預設抓全部登記來源、輸出到 ``docs/news/日報/YYYY-MM-DD.md``（相對專案根目錄）；
同一日期重跑覆寫同一檔案（冪等）。全部來源失敗時不覆寫既有日報並回傳 1。
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from kstock.news.fetch import fetch_all
from kstock.news.report import render_daily_report, report_path, write_daily_report
from kstock.news.sources import select_sources

TAIPEI = ZoneInfo("Asia/Taipei")


def main(
    argv: list[str] | None = None,
    *,
    client: httpx.Client | None = None,
    output_dir: Path | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="kstock.news",
        description="抓取公開 RSS 並產生每日台股新聞日報（Markdown，依產業分類）",
    )
    parser.add_argument("--date", default=None, help="日報日期 YYYY-MM-DD（預設今天，Asia/Taipei）")
    parser.add_argument(
        "--output-dir",
        default=None,
        help="輸出目錄（預設 <專案根目錄>/docs/news/日報）",
    )
    parser.add_argument(
        "--source",
        action="append",
        default=None,
        help="來源 id，可重複或以逗號分隔（預設全部，例如 yahoo、udn）",
    )
    parser.add_argument("--max-items", type=int, default=30, help="最多收錄則數（預設 30）")
    parser.add_argument("--timeout", type=float, default=15.0, help="每個 HTTP 請求逾時秒數（預設 15）")
    parser.add_argument("--dry-run", action="store_true", help="只印出日報內容，不寫入檔案")
    args = parser.parse_args(argv)

    try:
        target_date = date.fromisoformat(args.date) if args.date else _today_taipei()
    except ValueError:
        parser.error(f"--date 格式錯誤：{args.date!r}（須為 YYYY-MM-DD）")
    if args.max_items < 1:
        parser.error("--max-items 須為正整數")
    if args.timeout <= 0:
        parser.error("--timeout 須為正數")

    source_ids = _split_ids(args.source)
    try:
        sources = select_sources(source_ids)
    except ValueError as exc:
        parser.error(str(exc))

    own_client = client is None
    if own_client:
        client = httpx.Client(timeout=args.timeout, follow_redirects=True)
    try:
        items, errors = fetch_all(client, sources, target_date, max_items=args.max_items)
    finally:
        if own_client:
            client.close()

    if len(errors) == len(sources) and not items:
        print(f"新聞日報產生失敗：全部來源皆失敗（{'; '.join(errors.values())}）", file=sys.stderr)
        return 1

    content = render_daily_report(
        target_date, items, source_errors=errors, queried_sources=sources
    )
    if args.dry_run:
        print(content, end="")
        return 0

    if output_dir is not None:
        dest_dir = output_dir
    elif args.output_dir:
        dest_dir = Path(args.output_dir)
    else:
        dest_dir = _default_output_dir()
    path = write_daily_report(report_path(dest_dir, target_date), content)
    print(f"日報已產生：{path}（收錄 {len(items)} 則）")
    for source_id, message in errors.items():
        print(f"警告：來源 {source_id} 失敗：{message}", file=sys.stderr)
    return 0


def _today_taipei() -> date:
    from datetime import datetime

    return datetime.now(TAIPEI).date()


def _split_ids(raw: list[str] | None) -> list[str] | None:
    if not raw:
        return None
    return [part.strip() for value in raw for part in value.split(",") if part.strip()]


def _default_output_dir() -> Path:
    from kstock.config.settings import settings

    return settings.project_root / "docs" / "news" / "日報"


if __name__ == "__main__":
    sys.exit(main())
