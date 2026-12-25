"""`python -m kstock.ops` 的參數解析與人看的輸出（`--json` 給程式用）。"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta
from typing import TextIO

from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.daemon.calendar_view import CalendarView
from kstock.daemon.jobspec import load_jobs
from kstock.daemon.registry import default_registry
from kstock.daemon.runstore import RunStore, list_runs
from kstock.daemon.scheduler import Scheduler
from kstock.daemon.status import build_snapshot
from kstock.ingest.job import JobFunction
from kstock.ingest.lock import LockBusy, collector_lock
from kstock.obs import TAIPEI, Clock, now_taipei, setup_logging
from kstock.obs.alerts import AlertStore
from kstock.obs.formatter import CATEGORIES
from kstock.obs.health import evaluate, load_freshness_rules
from kstock.ops import users
from kstock.ops.logquery import LEVELS, query_logs
from kstock.ops.rerun import rerun
from kstock.storage.market import MarketStore
from kstock.storage.market_sql import MARKET_TABLES
from kstock.storage.parquet import ParquetStore

_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m kstock.ops", description="kstock 維運與除錯")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str, json_flag: bool = True) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=help_text)
        if json_flag:
            command.add_argument("--json", action="store_true", help="輸出 JSON")
        return command

    add("status", "燈號、各表最新日、工作現況、未解告警")

    jobs = add("jobs", "工作執行紀錄（新到舊）")
    jobs.add_argument("--since", help="例：3d、12h、2026-12-20")
    jobs.add_argument("--state", help="例：failed、retry_wait、quarantined")
    jobs.add_argument("--job")
    jobs.add_argument("--limit", type=int, default=50)

    logs = add("logs", "查分類日誌")
    logs.add_argument("--run", help="run_id")
    logs.add_argument("--job")
    logs.add_argument("--category", choices=CATEGORIES)
    logs.add_argument("--level", choices=LEVELS, type=str.upper, help="最低等級")
    logs.add_argument("--since", help="例：3d、12h、2026-12-20")
    logs.add_argument("--limit", type=int, default=200)

    payload = add("payload", "列出某次執行保存的原始回應", json_flag=False)
    payload.add_argument("run_id")

    again = add("rerun", "拿鎖重跑一個工作（冪等）", json_flag=False)
    again.add_argument("job")
    again.add_argument("--date", type=date.fromisoformat, help="預設：最近一次已到觸發時間的日期")
    again.add_argument("--no-wait", action="store_true", help="排隊後不等結果")

    rebuild = add("rebuild-cache", "由資料庫重建行情快取檔（先停 collector）", json_flag=False)
    rebuild.add_argument("--table", choices=MARKET_TABLES)
    rebuild.add_argument("--year", type=int)

    alerts = add("alerts", "告警")
    alerts.add_argument("--open", action="store_true", help="只看未解")
    users.add_parser(commands)
    return parser


def _since(text: str | None, now: datetime) -> datetime | None:
    if text is None:
        return None
    if match := re.fullmatch(r"(\d+)([dh])", text):
        amount, unit = int(match.group(1)), match.group(2)
        return now - (timedelta(days=amount) if unit == "d" else timedelta(hours=amount))
    value = datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=TAIPEI)


def _dump(value, out: TextIO) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2), file=out)


def _status(args, settings, now, out) -> int:
    report = evaluate(build_snapshot(settings, now), load_freshness_rules(settings.contracts_dir))
    status = report.to_status()
    if args.json:
        _dump(status, out)
        return 0
    age = status["heartbeat_age_s"]
    print(f"燈號：{status['overall']}　心跳：{'無' if age is None else f'{age:.0f} 秒前'}", file=out)
    print(f"資料版本：{status['data_version']}　磁碟剩餘：{status['disk_free_gb']:.1f} GB", file=out)
    for reason in status["reasons"]:
        print(f"  [{reason['light']}] {reason['rule']}: {reason['detail']}", file=out)
    print("資料表：", file=out)
    for table in status["tables"]:
        print(
            f"  {table['table']:<15} 至 {table['last_date']}　落後 {table['lag_trading_days']}　{table['light']}",
            file=out,
        )
    print("工作：", file=out)
    for job in status["jobs"]:
        print(f"  {job['job']:<15} {job['last_state'] or '-':<16} {job['last_run_id'] or ''}", file=out)
    print(f"未解告警：{status['open_alerts']}", file=out)
    return 0


def _jobs(args, settings, now, out) -> int:
    runs = list_runs(settings, since=_since(args.since, now), state=args.state, job=args.job, limit=args.limit)
    if args.json:
        _dump({"runs": runs}, out)
        return 0
    if not runs:
        print("沒有符合的紀錄", file=out)
    for run in runs:
        print(
            f"{run['trade_date']} {run['job']:<15} {run['state']:<15} 第{run['attempt']}次 {run['trigger']:<8} "
            f"{run['error_type'] or '':<23} {run['run_id']}",
            file=out,
        )
        if run["message"] and run["state"] != "success":
            print(f"    {run['message']}", file=out)
    return 0


def _event_line(event: dict) -> str:
    line = f"{event.get('ts')} {event.get('level'):<7} {str(event.get('logger', '')).removeprefix('kstock.')} "
    line += f"{event.get('event')}: {event.get('msg', '')}"
    tags = [f"{k}={event[k]}" for k in ("job", "run_id", "trade_date", "error_type", "payload_path") if event.get(k)]
    if tags:
        line += f" [{' '.join(tags)}]"
    if event.get("exc"):
        line += f"\n    {event['exc'].splitlines()[-1]}"
    return line


def _logs(args, settings, now, out) -> int:
    events, truncated = query_logs(
        settings.log_dir,
        run_id=args.run,
        job=args.job,
        category=args.category,
        level=args.level,
        since=_since(args.since, now),
        limit=args.limit,
    )
    if args.json:
        _dump({"events": events, "truncated": truncated}, out)
        return 0
    for event in events:
        print(_event_line(event), file=out)
    if truncated:
        print(f"（只顯示最新 {args.limit} 筆；用 --limit 調整）", file=out)
    if not events:
        print("沒有符合的日誌", file=out)
    return 0


def _payload(args, settings, out) -> int:
    if not _RUN_ID_RE.fullmatch(args.run_id):
        print("run_id 只能含英數、底線、連字號", file=out)
        return 2
    folder = settings.log_dir / "payloads" / args.run_id
    files = sorted(folder.glob("*")) if folder.is_dir() else []
    if not files:
        print(f"沒有 {args.run_id} 的現場檔", file=out)
        return 1
    for path in files:
        print(f"{path.stat().st_size:>10}  {path}", file=out)
    return 0


def _alerts(args, settings, out) -> int:
    alerts = AlertStore.from_settings(settings, readonly=True).list(open_only=args.open)
    if args.json:
        _dump({"alerts": alerts}, out)
        return 0
    if not alerts:
        print("沒有告警", file=out)
    for alert in alerts:
        print(
            f"[{alert['light']}] {alert['state']:<8} {alert['rule']}/{alert['key']}　自 {alert['first_at']}　"
            f"{alert['message']}",
            file=out,
        )
    return 0


def _rebuild_cache(args, settings, out) -> int:
    try:
        with collector_lock(settings, wait=False):
            rebuilt = MarketStore(settings_=settings).rebuild(args.table, args.year)
    except LockBusy:
        print("collector 鎖被占用：先停 collector 再執行", file=out)
        return 2
    for partition in rebuilt:
        print(f"已重建 {partition}", file=out)
    if not rebuilt:
        print("資料庫裡沒有符合的資料", file=out)
    return 0 if rebuilt else 1


def _rerun(args, settings, registry, clock, sleep, out) -> int:
    jobs = load_jobs(settings.contracts_dir)
    if args.job not in jobs:
        print(f"未知的工作：{args.job}（可用：{', '.join(jobs)}）", file=out)
        return 2
    setup_logging(settings, clock=clock)
    day = args.date
    if day is None:
        runs = RunStore.from_settings(settings, readonly=True)
        try:
            calendar = CalendarView(ParquetStore(settings_=settings))
            day = Scheduler(jobs, runs, calendar).default_trade_date(jobs[args.job], now_taipei(clock))
        finally:
            runs.close()
        if day is None:
            print("推算不出日期，請用 --date 指定", file=out)
            return 2
    return rerun(
        settings, args.job, day, registry=registry, clock=clock, sleep=sleep, out=out, wait=not args.no_wait
    )


def main(
    argv: list[str] | None = None,
    *,
    settings: Settings | None = None,
    registry: Mapping[str, JobFunction] | None = None,
    clock: Clock = now_taipei,
    sleep: Callable[[float], None] = time.sleep,
    out: TextIO | None = None,
) -> int:
    args = _parser().parse_args(argv)
    settings = settings or default_settings
    out = out or sys.stdout
    now = now_taipei(clock)
    try:
        if args.command == "status":
            return _status(args, settings, now, out)
        if args.command == "jobs":
            return _jobs(args, settings, now, out)
        if args.command == "logs":
            return _logs(args, settings, now, out)
        if args.command == "payload":
            return _payload(args, settings, out)
        if args.command == "rebuild-cache":
            return _rebuild_cache(args, settings, out)
        if args.command == "alerts":
            return _alerts(args, settings, out)
        if args.command == "user":
            return users.run(args, settings, out)
        return _rerun(args, settings, registry or default_registry(settings), clock, sleep, out)
    except KeyboardInterrupt:
        print("中斷；已排隊的重跑請求仍會由 collector 執行", file=out)
        return 1
    except ValueError as exc:
        print(f"錯誤：{exc}", file=out)
        return 2
