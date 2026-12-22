"""`python -m kstock.backfill --official`：官方全市場逐日表回補（ADR 0008）。

每主機間隔 6 秒、上市與上櫃交錯；台北 14:00–19:30 不發請求（放掉 collector 鎖、到點續跑）；
以（表, 市場, 期間）記 checkpoint，**正本寫成功後才記 done**，同一月份的行情／法人／融資券併成一批寫入。
不動 `IngestState`：只寫今天以前、且早於暫值交易日的資料。操作說明見 docs/guides/backfill.md。
"""

from __future__ import annotations

import bisect
import signal
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

import httpx
import polars as pl

from kstock.adapters.official import MIN_INTERVAL_S, OfficialClient, RawResponse
from kstock.backfill_state import (
    FINISHED,
    BackupError,
    Checkpoint,
    Row,
    checkpoint_path,
    ensure_backup,
    latest_backup,
)
from kstock.backfill_units import (
    DAILY_TABLES,
    DEFAULT_START,
    HOSTS,
    MARKETS,
    MONTHLY_SNAPSHOT,
    QUIET_END,
    QUIET_START,
    TABLES,
    Unit,
    build_units,
    calendar_days,
    candidate_days,
    data_table,
    empty_frame,
    era_floors,
    fetchers,
    finish_time,
    parse,
    request_counts,
)
from kstock.config.settings import Settings
from kstock.config.settings import settings as default_settings
from kstock.ingest.audit import write_audited
from kstock.ingest.chips import check_shares, shares_count_problems
from kstock.ingest.corporate import fetch_events
from kstock.ingest.gate import check_frame, count_problems
from kstock.ingest.job import IngestState, save_payload
from kstock.ingest.lock import CollectorLock
from kstock.obs import (
    TAIPEI,
    Clock,
    NetworkError,
    RateLimited,
    UpstreamSchemaChanged,
    get_logger,
    log_event,
    new_run_id,
    now_taipei,
    run_context,
)
from kstock.storage.parquet import ParquetStore

EXIT_OK, EXIT_ERROR, EXIT_PENDING, EXIT_LOCKED = 0, 1, 3, 4
RATE_LIMIT_BACKOFF_S = (60, 180, 420)  # 三次退避後仍限流就結束
NETWORK_BACKOFF_S = (5, 15, 45)
MAX_FAILED_STREAK = 5  # 同一（表, 市場）連續失敗就停掉該串，避免整段白打
MAX_QUARANTINE_STREAK = 3
_LOOKBACK = timedelta(days=14)  # 同 ingest.gate 的基準回看天數
_OFFICIAL_SOURCE = {"TSE": "twse", "OTC": "tpex"}
_STOP_TEXT = {
    "signal": "收到中斷訊號",
    "max_requests": "達到 --max-requests",
    "until": "到達 --until 時間",
    "rate_limited": "連續限流",
    "locked": "暫停後拿不回 collector 鎖（daemon 啟動了？）",
}

_log = get_logger("ingest", "backfill")
_gate_log = get_logger("quality", "backfill")


@dataclass(frozen=True)
class Options:
    start: date = DEFAULT_START
    end: date | None = None  # None ＝ 昨天
    tables: tuple[str, ...] = TABLES
    markets: tuple[str, ...] = MARKETS
    max_requests: int | None = None
    until: str | None = None  # HH:MM
    refetch: bool = False
    dry_run: bool = False


class _Stop(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _PacedClient(OfficialClient):
    """每次請求前經過回補的節流、禁止時段與停止條件（含 `fetch_events` 內部的請求）。"""

    def __init__(self, client: httpx.Client, gate: Callable[[str], None], sleep) -> None:
        super().__init__(client, min_interval_s=0, sleep=sleep)
        self._gate = gate

    def get(self, source: str, endpoint: str, url: str, params: Mapping[str, str] | None = None) -> RawResponse:
        self._gate(httpx.URL(url).host)
        return super().get(source, endpoint, url, params)


class _Baselines:
    """列數閘門的基準：該市場前一個有官方來源資料的日期（14 天內）的列數。"""

    def __init__(self, store: ParquetStore) -> None:
        self.store = store
        self._counts: dict[tuple[str, str], tuple[list[date], dict[date, int]]] = {}

    def _load(self, table: str, market: str) -> tuple[list[date], dict[date, int]]:
        if (table, market) not in self._counts:
            counts: dict[date, int] = {}
            official = pl.col("source") == _OFFICIAL_SOURCE[market]
            for path in self.store.normalized_files(table):
                lazy = pl.scan_parquet(path, hive_partitioning=False).filter(official)
                counts.update(lazy.group_by("date").len().collect().iter_rows())
            self._counts[table, market] = (sorted(counts), counts)
        return self._counts[table, market]

    def before(self, table: str, market: str, day: date) -> int:
        days, counts = self._load(table, market)
        index = bisect.bisect_left(days, day)
        if index and days[index - 1] >= day - _LOOKBACK:
            return counts[days[index - 1]]
        return 0

    def add(self, table: str, market: str, day: date, rows: int) -> None:
        days, counts = self._load(table, market)
        if day not in counts:
            bisect.insort(days, day)
        counts[day] = rows

    def clear(self) -> None:
        self._counts.clear()


def _clip_end(options: Options, settings: Settings, today: date) -> date:
    """只寫今天以前的資料；還有暫值交易日時，停在它的前一天（不動暫值／最終值語意）。"""
    end = today - timedelta(days=1)
    pending = IngestState.load(settings).provisional_volume_date
    if pending is not None:
        end = min(end, pending - timedelta(days=1))
    return min(end, options.end or end)


def resume_command(options: Options) -> str:
    parts = ["uv run python -m kstock.backfill --official", f"--start {options.start}"]
    if options.end:
        parts.append(f"--end {options.end}")
    parts.append(f"--tables {','.join(options.tables)} --markets {','.join(options.markets)}")
    return " ".join(parts)


class _Runner:
    def __init__(
        self, options: Options, settings: Settings, client: httpx.Client, clock: Clock,
        sleep: Callable[[float], None], monotonic: Callable[[], float], out: Callable[[str], None],
        floors: Mapping[tuple[str, str], int] | None,
    ) -> None:
        self.options, self.settings, self.clock = options, settings, clock
        self.sleep, self.monotonic, self.out, self.floors = sleep, monotonic, out, floors
        self.store = ParquetStore(settings_=settings)
        self.checkpoint = Checkpoint(checkpoint_path(settings))
        self.lock = CollectorLock(settings)
        self.client = _PacedClient(client, self._before_request, sleep)
        self.baselines = _Baselines(self.store)
        self.run_id = new_run_id("backfill", self._now())
        self.sent = 0
        self.stopping = False
        self.deadline: datetime | None = None
        self.next_at: dict[str, float] = {}
        self.last_host = HOSTS["TSE"]
        self.queues: dict[str, deque[Unit]] = {}
        self.partial: dict[str, list] = {}  # 多次請求的單位抓到一半的回應
        self.buffers: dict[tuple[str, str], list[tuple[Unit, pl.DataFrame]]] = {}
        self.statuses: dict[tuple[str, str, str], str] = {}
        self.known: set[date] = set()
        self.halted: set[tuple[str, str]] = set()
        self.skipped = 0
        self.failed_streak: Counter = Counter()
        self.quarantine_streak: Counter = Counter()
        self.rate_hits: Counter = Counter()
        self.net_hits: Counter = Counter()
        self.recorded: Counter = Counter()
        self.overridden = 0
        self.schema_broken = False

    def _now(self) -> datetime:
        return self.clock().astimezone(TAIPEI)

    # ---------------------------------------------------------------- 節流、禁止時段、停止條件

    def _before_request(self, host: str) -> None:
        while True:
            if self.options.max_requests is not None and self.sent >= self.options.max_requests:
                raise _Stop("max_requests")
            wait = max(0.0, self.next_at.get(host, 0.0) - self.monotonic())
            ready = self._now() + timedelta(seconds=wait)
            if self.deadline is not None and ready >= self.deadline:
                raise _Stop("until")
            if QUIET_START <= ready.time() < QUIET_END:
                self._pause()
                continue
            if wait <= 0.001:
                break
            if wait > 30 and self.stopping:  # 退避中收到中斷：不必等完
                raise _Stop("signal")
            self.sleep(min(wait, 5.0))
        self.next_at[host] = self.monotonic() + MIN_INTERVAL_S
        self.last_host = host
        self.sent += 1

    def _pause(self) -> None:
        """寫出緩衝、放掉鎖，睡到 19:30 再取回。"""
        self._flush_all()
        self.lock.release()
        resume = self._now().replace(hour=QUIET_END.hour, minute=QUIET_END.minute, second=0, microsecond=0)
        if self.deadline is not None and self.deadline <= resume:
            raise _Stop("until")
        self.out(f"{QUIET_START:%H:%M}–{QUIET_END:%H:%M} 不發請求，暫停到 {resume:%H:%M}（已放掉 collector 鎖）")
        while (remaining := (resume - self._now()).total_seconds()) > 0:
            if self.stopping:
                raise _Stop("signal")
            self.sleep(min(remaining, 5.0))
        if not self.lock.acquire():
            raise _Stop("locked")
        self.baselines.clear()  # 暫停期間正本可能被別人改過
        self.out("恢復回補")

    def _on_signal(self, signum, frame) -> None:
        if self.stopping:
            raise KeyboardInterrupt
        self.stopping = True
        self.out("收到中斷訊號：目前單位完成後結束（再按一次立即中止）")

    # ---------------------------------------------------------------- 紀錄

    def _record(self, unit: Unit, status: str, *, message: str = "", quarantine: str = "") -> None:
        self.statuses[unit.key] = status
        self.recorded[status] += 1
        self.checkpoint.set_many([(unit.key, Row(status, 0, message, quarantine))], self._now())

    def _fail(self, unit: Unit, message: str) -> None:
        self._record(unit, "failed", message=message)
        self.out(f"失敗 {unit.table} {unit.market} {unit.period}：{message}")
        log_event(_log, "WARNING", "backfill_unit_failed", message, table=unit.table, market=unit.market,
                  period=unit.period)
        self.failed_streak[unit.stream] += 1
        if self.failed_streak[unit.stream] >= MAX_FAILED_STREAK:
            self._halt(unit, f"連續 {MAX_FAILED_STREAK} 次失敗")

    def _halt(self, unit: Unit, why: str) -> None:
        self.halted.add(unit.stream)
        self.out(f"停止 {unit.table} {unit.market}（{why}）；其他表繼續")

    def _revive_holidays(self, day: date) -> None:
        """這天確實有成交：之前記成休市的單位改回待抓。"""
        period = day.isoformat()
        for (table, market, when), status in list(self.statuses.items()):
            if status == "holiday" and when == period:
                unit = Unit(table, market, when, day, day)
                self._record(unit, "failed", message="另一張官方表當天有資料，非休市，下次重抓")

    # ---------------------------------------------------------------- 閘門與寫入

    def _no_data(self, unit: Unit) -> None:
        if unit.table == MONTHLY_SNAPSHOT:  # 記 holiday 會讓整個月靜默缺漏
            self._fail(unit, f"{unit.start} 查無發行股數（該月最後一個已知交易日）")
            return
        if unit.table in DAILY_TABLES:
            trading = unit.start in self.known
        else:
            trading = any(unit.start <= d <= unit.end for d in self.known)
        if trading:
            self._fail(unit, "庫內認為是交易日，官方表卻沒有資料")
        else:
            self._record(unit, "holiday" if unit.complete else "partial", message="官方查無資料")

    def _problems(self, unit: Unit, table: str, frame: pl.DataFrame) -> list[str]:
        problems = _value_problems(table, frame)
        if unit.table == MONTHLY_SNAPSHOT:
            floors = self.floors if self.floors is not None else era_floors(unit.start)
            baseline = self.baselines.before(table, unit.market, unit.start)
            problems += shares_count_problems(unit.market, frame.height, baseline, floors)
        if unit.table == "index" and unit.market == "TSE":
            if absent := sorted({"TAIEX", "TAIEX_TRI"} - set(frame["index_id"])):
                problems.append(f"同月缺少 {'、'.join(absent)}")
        if unit.table in DAILY_TABLES:
            floors = self.floors if self.floors is not None else era_floors(unit.start)
            baseline = self.baselines.before(table, unit.market, unit.start)
            problems += count_problems(table, unit.market, frame.height, baseline, floors)
        return problems

    def _quarantine(self, unit: Unit, table: str, frame: pl.DataFrame, problems: list[str]) -> None:
        run = f"{self.run_id}-{unit.market}-{unit.period}"
        path = self.store.write_quarantine(table, frame, run)
        message = "；".join(problems)
        self._record(unit, "quarantined", message=message, quarantine=str(path))
        self.out(f"隔離 {unit.table} {unit.market} {unit.period}：{message}")
        log_event(_gate_log, "ERROR", "gate_failed", message, error_type="quality_gate", trade_date=unit.start,
                  rows=frame.height, table=table, market=unit.market, quarantine=path)
        self.quarantine_streak[unit.stream] += 1
        if self.quarantine_streak[unit.stream] >= MAX_QUARANTINE_STREAK:
            self._halt(unit, f"連續 {MAX_QUARANTINE_STREAK} 次隔離，放行後再續跑")

    def _accept_frame(self, unit: Unit, frame: pl.DataFrame | None) -> None:
        if frame is None:
            self._no_data(unit)
            return
        self.failed_streak[unit.stream] = 0
        table = data_table(unit.table)
        if unit.table != "adj_event" and (problems := self._problems(unit, table, frame)):
            self._quarantine(unit, table, frame, problems)
            return
        self.quarantine_streak[unit.stream] = 0
        if unit.table in DAILY_TABLES:
            self.known.add(unit.start)
            self._revive_holidays(unit.start)
        if unit.table in (*DAILY_TABLES, MONTHLY_SNAPSHOT):
            self.baselines.add(table, unit.market, unit.start, frame.height)
        key = (table, unit.market)
        if (buffer := self.buffers.get(key)) and f"{buffer[0][0].start:%Y-%m}" != f"{unit.start:%Y-%m}":
            self._flush(key)
        self.buffers.setdefault(key, []).append((unit, frame))
        self.statuses[unit.key] = "done" if unit.complete else "partial"
        if unit.table not in DAILY_TABLES:
            self._flush(key)

    def _flush(self, key: tuple[str, str]) -> None:
        items = self.buffers.pop(key, None)
        if not items:
            return
        table, market = key
        stats = write_audited(self.store, table, pl.concat([frame for _, frame in items]))
        entries = [(u.key, Row("done" if u.complete else "partial", f.height)) for u, f in items]
        self.checkpoint.set_many(entries, self._now())
        self.recorded.update(row.status for _, row in entries)
        self.overridden += stats.overridden if stats else 0
        remaining = sum(len(q) for q in self.queues.values())
        self.out(
            f"寫入 {table} {market} {items[0][0].period}～{items[-1][0].period}：{sum(f.height for _, f in items):,} 列"
            f"（覆寫 FinMind 等 {stats.overridden if stats else 0:,}），剩 {remaining:,} 個單位"
        )

    def _flush_all(self) -> None:
        for key in list(self.buffers):
            self._flush(key)

    # ---------------------------------------------------------------- 排程

    def _next_queue(self) -> str | None:
        if self.stopping:  # 只把抓到一半的單位做完
            names = list(self.partial)
        elif self.queues.get("ALL"):
            return "ALL"
        else:
            names = [name for name in MARKETS if self.queues.get(name)]
        return min(names, key=lambda n: self.next_at.get(HOSTS[n], 0.0), default=None)

    def _closed_by_daily(self, unit: Unit) -> bool:
        """行情已判定休市且庫內不認得這天：法人、融資券不必再打。"""
        return (
            unit.table in DAILY_TABLES and unit.table != "daily" and unit.start not in self.known
            and self.statuses.get(("daily", unit.market, unit.period)) == "holiday"
        )

    def _snap_month(self, unit: Unit) -> Unit:
        """月單位的請求日改成該月（不晚於原定日）最後一個已知交易日；本次行情回補新認得的日子也算。"""
        first = unit.start.replace(day=1)
        known = [d for d in self.known if first <= d <= unit.end]
        day = max(known, default=unit.start)
        return unit if day == unit.start else replace(unit, start=day, end=day)

    def _step(self, name: str) -> None:
        """對佇列首的單位發一個請求；抓齊就解析、過閘門、入緩衝。"""
        queue = self.queues[name]
        if queue[0].table == MONTHLY_SNAPSHOT:
            queue[0] = self._snap_month(queue[0])
        unit = queue[0]
        if unit.table == "adj_event":
            events = fetch_events(self.client, unit.start, unit.end)
            self._reset_hits()
            queue.popleft()
            if events.height:
                self._accept_frame(unit, events)
            else:
                self._record(unit, "done" if unit.complete else "partial", message="沒有事件")
            return
        requests = fetchers(unit, self.settings.twse_base_url)
        payloads = self.partial.setdefault(name, [])
        payloads.append(requests[len(payloads)](self.client))
        if len(payloads) < len(requests):
            return
        self._reset_hits()  # 整個單位成功才算恢復：出錯時整單重抓，部分成功不能歸零
        frame = parse(unit, payloads)
        del self.partial[name]
        queue.popleft()
        self._accept_frame(unit, frame if frame is not None and frame.height else None)

    def _reset_hits(self) -> None:
        self.rate_hits[self.last_host] = self.net_hits[self.last_host] = 0

    def _handle_error(self, name: str, exc: Exception) -> None:
        self.partial.pop(name, None)  # 整個單位重抓
        unit, host = self.queues[name][0], self.last_host
        if isinstance(exc, RateLimited):
            self.rate_hits[host] += 1
            if self.rate_hits[host] > len(RATE_LIMIT_BACKOFF_S):
                raise _Stop("rate_limited")
            delay = RATE_LIMIT_BACKOFF_S[self.rate_hits[host] - 1]
            self.next_at[host] = self.monotonic() + delay
            self.out(f"限流（{host}）：{delay} 秒後重試（第 {self.rate_hits[host]} 次）")
            log_event(_log, "WARNING", "backfill_rate_limited", str(exc), error_type="rate_limited", host=host)
            return
        if isinstance(exc, NetworkError):
            self.net_hits[host] += 1
            if self.net_hits[host] <= len(NETWORK_BACKOFF_S):
                self.next_at[host] = self.monotonic() + NETWORK_BACKOFF_S[self.net_hits[host] - 1]
                return
            self.net_hits[host] = 0
            self.queues[name].popleft()
            self._fail(unit, str(exc))
            return
        # 版式改變：不猜測解析，停掉該（表, 市場）
        payload = save_payload(self.settings, self.run_id, self.client.last) if self.client.last else None
        self.queues[name].popleft()
        self.schema_broken = True
        self._fail(unit, f"{exc}（現場：{payload}）")
        self._halt(unit, "官方版式改變")

    def _loop(self) -> None:
        while (name := self._next_queue()) is not None:
            unit = self.queues[name][0]
            if unit.stream in self.halted:
                self.queues[name].popleft()
                self.partial.pop(name, None)
                self.skipped += 1
            elif self._closed_by_daily(unit):
                self.queues[name].popleft()
                self._record(unit, "holiday", message="同日行情查無資料")
            else:
                try:
                    self._step(name)
                except (RateLimited, NetworkError, UpstreamSchemaChanged) as exc:
                    self._handle_error(name, exc)
        if self.stopping and any(self.queues.values()):
            raise _Stop("signal")

    # ---------------------------------------------------------------- 入口

    def run(self) -> int:
        with run_context(job="backfill", run_id=self.run_id):
            if not self.lock.acquire():
                self.out("collector 鎖被占用（daemon 執行中？）：回補只能在 daemon 停止時執行")
                return EXIT_LOCKED
            try:
                return self._locked_run()
            finally:
                self.lock.release()

    def _locked_run(self) -> int:
        options = self.options
        end = _clip_end(options, self.settings, self._now().date())
        self.known, closed = calendar_days(self.store)
        days = candidate_days(options.start, end, self.known, closed)
        queues = build_units(options.tables, options.markets, options.start, end, days)
        if options.refetch:
            self.checkpoint.forget(u.key for q in queues.values() for u in q)
        rows = self.checkpoint.all()
        self.statuses = {key: row.status for key, row in rows.items()}
        self.known |= {date.fromisoformat(p) for (t, _, p), s in self.statuses.items() if t == "daily" and s == "done"}
        self.queues = {
            name: deque(u for u in q if self.statuses.get(u.key) not in FINISHED) for name, q in queues.items()
        }
        total = sum(len(q) for q in self.queues.values())
        if not total:
            self.out(f"{options.start} ～ {end} 沒有待回補的單位")
            return EXIT_OK
        try:
            backup = ensure_backup(self.settings, self._now())
        except (BackupError, OSError) as exc:
            self.out(f"備份正本失敗，未發任何請求：{exc}")
            return EXIT_ERROR
        self.out(f"回補 {options.start} ～ {end}：{total:,} 個單位；回補前備份：{backup or '（正本是空的）'}")
        if options.until:
            hour, minute = (int(p) for p in options.until.split(":"))
            self.deadline = self._now().replace(hour=hour, minute=minute, second=0, microsecond=0)
            if self.deadline <= self._now():
                self.deadline += timedelta(days=1)

        previous = {}
        if threading.current_thread() is threading.main_thread():
            previous = {s: signal.signal(s, self._on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
        stop = None
        try:
            try:
                self._loop()
            except _Stop as exc:
                stop = exc.reason
            except Exception:
                self._flush_all()  # 先保住已抓到的資料再往外丟
                raise
            self._flush_all()
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)
        return self._summary(stop, total)

    def _summary(self, stop: str | None, total: int) -> int:
        remaining = sum(len(q) for q in self.queues.values()) + self.skipped
        bad = sum(1 for s in self.statuses.values() if s in ("failed", "quarantined"))
        counts = "、".join(f"{name} {n:,}" for name, n in sorted(self.recorded.items()))
        self.out(
            f"本次：{self.sent:,} 次請求、{counts or '無完成單位'}、覆寫 {self.overridden:,} 列；"
            f"未處理 {remaining:,}／{total:,}，checkpoint 內 failed＋quarantined {bad:,}"
        )
        log_event(_log, "INFO", "backfill_finished", "回補結束", rows=self.recorded["done"], requests=self.sent,
                  remaining=remaining, stop=stop)
        if stop:
            self.out(f"停止原因：{_STOP_TEXT[stop]}")
        if stop or remaining or bad:
            self.out(f"續跑：{resume_command(self.options)}")
        if stop == "locked":
            return EXIT_LOCKED
        if self.schema_broken:
            return EXIT_ERROR
        return EXIT_PENDING if stop or remaining or bad else EXIT_OK


def _value_problems(table: str, frame: pl.DataFrame) -> list[str]:
    """逐日的欄值檢查（回補與人工放行共用）。"""
    problems = []
    for (day,), part in frame.partition_by("date", as_dict=True).items():
        problems += check_shares(part, day) if table == MONTHLY_SNAPSHOT else check_frame(table, part, day)
    return problems


def run_official(
    options: Options,
    *,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
    clock: Clock = now_taipei,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
    out: Callable[[str], None] = print,
    floors: Mapping[tuple[str, str], int] | None = None,
) -> int:
    """執行回補（`dry_run` 只列計畫）；回傳 exit code（0 完成、3 尚有未完成、4 拿不到鎖、1 其他錯誤）。"""
    settings = settings or default_settings
    if options.dry_run:
        for line in plan_lines(options, settings, clock().astimezone(TAIPEI)):
            out(line)
        return EXIT_OK
    client = client or httpx.Client(timeout=60.0, follow_redirects=True)
    return _Runner(options, settings, client, clock, sleep, monotonic, out, floors).run()


# ---------------------------------------------------------------- 人工放行、進度、dry-run


def accept_quarantine(
    specs: list[str], *, settings: Settings | None = None, out: Callable[[str], None] = print, clock: Clock = now_taipei
) -> int:
    """放行隔離批次：`YYYY-MM-DD` 或 `表:市場:YYYY-MM-DD`。不連網，欄值檢查照舊，只略過列數檢查。"""
    settings = settings or default_settings
    lock = CollectorLock(settings)
    if not lock.acquire():
        out("collector 鎖被占用（daemon 執行中？）")
        return EXIT_LOCKED
    try:
        checkpoint = Checkpoint(checkpoint_path(settings))
        held = {key: row for key, row in checkpoint.all().items() if row.status == "quarantined"}
        chosen = {}
        for spec in specs:
            *scope, period = spec.split(":")
            matched = {k: r for k, r in held.items() if k[2] == period and list(k[: len(scope)]) == scope}
            if not matched:
                out(f"沒有符合 {spec} 的隔離單位（用 --status 查看）")
                return EXIT_ERROR
            chosen.update(matched)
        now = clock().astimezone(TAIPEI)
        ensure_backup(settings, now)
        store, code = ParquetStore(settings_=settings), EXIT_OK
        for (table, market, period), row in chosen.items():
            target, frame = data_table(table), pl.read_parquet(row.quarantine)
            if problems := _value_problems(target, frame):
                out(f"不放行 {table} {market} {period}，欄值檢查不過：{'；'.join(problems)}")
                code = EXIT_ERROR
                continue
            write_audited(store, target, frame.select(empty_frame(table).columns))
            checkpoint.set_many([((table, market, period), Row("done", frame.height, "人工放行"))], now)
            log_event(_gate_log, "WARNING", "quarantine_accepted", f"人工放行 {table} {market} {period}",
                      rows=frame.height, table=target, market=market, problems=row.message)
            out(f"已放行 {table} {market} {period}：{frame.height:,} 列（原因：{row.message}）")
        return code
    finally:
        lock.release()


def status_lines(settings: Settings) -> list[str]:
    rows = Checkpoint(checkpoint_path(settings)).all()
    if not rows:
        return [f"還沒有 checkpoint（{checkpoint_path(settings)}）"]
    counts: dict[tuple[str, str], Counter] = {}
    for (table, market, _), row in rows.items():
        counts.setdefault((table, market), Counter())[row.status] += 1
    lines = [f"回補前備份：{latest_backup(settings) or '無'}"]
    for (table, market), counter in sorted(counts.items()):
        detail = "、".join(f"{name} {n:,}" for name, n in sorted(counter.items()))
        latest = max(p for (t, m, p), r in rows.items() if (t, m) == (table, market) and r.status in FINISHED + ("partial",)) \
            if any(counter[s] for s in (*FINISHED, "partial")) else "—"
        lines.append(f"{table:<14}{market:<4}{detail}；進度到 {latest}")
    bad = sorted((k, r) for k, r in rows.items() if r.status in ("failed", "quarantined"))
    lines += [f"  {r.status} {t} {m} {p}：{r.message[:160]}" for (t, m, p), r in bad[:40]]
    if len(bad) > 40:
        lines.append(f"  （其餘 {len(bad) - 40} 筆略）")
    return lines


def finmind_symbols(settings: Settings) -> list[str]:
    """上櫃法人官方沒有的期間（2008-01～2014-11）有上櫃行情的代碼。"""
    from kstock.backfill_units import FINMIND_OTC_INSTITUTIONAL as window

    daily = ParquetStore(settings_=settings)
    symbols: set[str] = set()
    for path in daily.normalized_files("daily"):
        lazy = pl.scan_parquet(path, hive_partitioning=False)
        found = lazy.filter((pl.col("market") == "OTC") & pl.col("date").is_between(*window)).select("symbol")
        symbols |= set(found.unique().collect()["symbol"])
    return sorted(symbols)


def plan_lines(options: Options, settings: Settings, now: datetime) -> list[str]:
    """不連網、不寫檔：各表 × 市場 × 年的請求數、各主機時間與 FinMind 補洞指令。"""
    store = ParquetStore(settings_=settings)
    end = _clip_end(options, settings, now.date())
    known, closed = calendar_days(store)
    days = candidate_days(options.start, end, known, closed)
    queues = build_units(options.tables, options.markets, options.start, end, days)
    finished = set()
    if not options.refetch:
        finished = {k for k, r in Checkpoint(checkpoint_path(settings)).all().items() if r.status in FINISHED}
    queues = {name: deque(u for u in q if u.key not in finished) for name, q in queues.items()}
    by_year, by_host = request_counts(queues, known, settings.twse_base_url)

    columns = sorted({(t, m) for t, m, _ in by_year}, key=lambda c: (TABLES.index(c[0]), c[1]))
    monthly = sum(n for (t, _, _), n in by_year.items() if t == MONTHLY_SNAPSHOT)
    lines = [
        f"[dry-run] 官方回補 {options.start} ～ {end}（不連網、不寫任何檔案；已完成的單位不計）",
        "交易日集合：正本 daily 既有日期 ∪ 日曆交易日 ∪ 日曆未標休市的平日。"
        f"本範圍庫內交易日 {sum(d in known for d in days):,}、另有 {sum(d not in known for d in days):,} 個平日待探測"
        "（多半是休市日，每個市場只花一次行情請求）。",
        "",
        "年度 | " + " | ".join(f"{t}/{m}" for t, m in columns),
    ]
    for year in sorted({y for *_, y in by_year}):
        lines.append(f"{year} | " + " | ".join(f"{by_year.get((t, m, year), 0):,}" for t, m in columns))
    lines.append("合計 | " + " | ".join(f"{sum(n for (t, m, _), n in by_year.items() if (t, m) == c):,}" for c in columns))
    tse, otc = by_host[HOSTS["TSE"]], by_host[HOSTS["OTC"]]
    longest = max(tse, otc)
    done_at = finish_time(now, longest)
    split = sum(
        2 for q in queues.values() for u in q
        if u.stream == ("institutional", "TSE") and u.start < date(2012, 5, 2) and u.start in known
    )
    lines += [
        "",
        f"上市主機請求：{tse:,}（約 {tse * MIN_INTERVAL_S / 3600:.1f} 小時）",
        f"上櫃主機請求：{otc:,}（約 {otc * MIN_INTERVAL_S / 3600:.1f} 小時）",
        f"合計請求：{tse + otc:,}；兩主機交錯並行，有效執行時間約 {longest * MIN_INTERVAL_S / 3600:.1f} 小時",
        f"現在起不中斷執行（每天扣掉 14:00–19:30，即每天最多 18.5 小時）：約 {done_at:%Y-%m-%d %H:%M} 完成"
        f"（{(done_at - now).total_seconds() / 86400:.1f} 個日曆天；未計限流退避與下載時間）",
        "對照 ADR 0008 的估算（上市約 4,700 交易日 × 4 表、約 31 小時）：除權息改為一年一次查詢（不是每日一張表）；"
        f"2012-05-02 前上市法人要三張分表（本次多 {split:,} 次）；指數按月查（上市每月 2 次）；"
        f"發行股數每市場每月 1 次（本次 {monthly:,} 次，已含在上列合計）。",
    ]
    if "institutional" in options.tables and "OTC" in options.markets:
        symbols = finmind_symbols(settings)
        estimate = f"{len(symbols):,} 檔 × 7 年 ≈ {len(symbols) * 7:,} 次請求" if symbols else "官方價量回補後才有上櫃名單"
        lines += [
            "",
            f"上櫃法人 2008-01～2014-11 官方沒有，由 FinMind 補（source='finmind'，本指令不執行；{estimate}，"
            "免費額度約 600 次/時）。官方上櫃價量回補完成後、daemon 停止時執行：",
            '  SYMBOLS="$(uv run python -m kstock.backfill --official --finmind-symbols)"',
            '  uv run python -m kstock.backfill --start 2008-01-01 --end 2014-11-30 --tables institutional'
            ' --symbols "$SYMBOLS" --resume-finmind',
        ]
    if store.normalized_files("daily"):
        size = sum(p.stat().st_size for p in settings.normalized_dir.rglob("*.parquet"))
        lines += ["", f"第一次寫入前會備份 {settings.normalized_dir}（目前 {size / 1e6:.0f} MB）到 data/backups/。"]
    return lines
