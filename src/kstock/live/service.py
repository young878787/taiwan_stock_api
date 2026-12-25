"""盤中輪詢服務：單一背景執行緒，跟著 API 程序啟動與停止。

`step()` 是一次決策（查或不查、多久後再來），時間由 `clock` 提供，測試用假時鐘逐步推進。
當日狀態可由留檔完整重建，所以程序重啟不需要另外存狀態。
"""

from __future__ import annotations

import fcntl
import os
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta
from typing import Protocol

from kstock.adapters.intraday.mis import MisClient, MisReply
from kstock.config.settings import Settings
from kstock.live import journal, universe
from kstock.live.bars import Bar, DayBook
from kstock.live.session import POLL_FROM, POLL_UNTIL, closing
from kstock.live.throttle import Throttle
from kstock.obs import TAIPEI, Clock, ErrorType, KstockError, classify, get_logger, log_event, now_taipei
from kstock.obs.alerts import AlertStore
from kstock.storage.parquet import ParquetStore

FOCUS_TTL = timedelta(seconds=90)
REST = timedelta(seconds=5)  # 收到回應後至少隔多久才查同一組
IDLE_CHECK_S = 30.0  # 非盤中時多久看一次時鐘
LIVE_DELAY_S = 20  # 落後在此之內標「即時」：來源 5 秒快照加上一輪輪詢
STALE_DELAY_S = 300  # 超過就標「中斷」
MAX_QUOTES = 100  # 契約 live_quotes 的上限
LIMIT_RULE = "live_daily_limit"
_log = get_logger("api", "live")


class Source(Protocol):
    def fetch(self, targets: Sequence[universe.Target], at: datetime) -> MisReply: ...

    def close(self) -> None: ...


class LiveService:
    def __init__(
        self,
        settings: Settings,
        *,
        watched: Callable[[], Iterable[Sequence[str]]],  # 每位使用者各自的自選股
        publish: Callable[[dict], None],
        source: Source | None = None,
        clock: Clock | None = None,
        alerts: AlertStore | None = None,
    ) -> None:
        self.settings = settings
        self._watched = watched
        self._publish = publish
        self._source = source or MisClient(settings)
        self._clock = clock
        self._alerts = alerts or AlertStore.from_settings(settings)
        self._store = ParquetStore(settings_=settings)
        self._lock = threading.Lock()  # 保護 book、focus；輪詢執行緒寫、請求執行緒讀
        self._focus: dict[str, tuple[str, datetime]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock_fd: int | None = None
        self._throttle = Throttle(settings.live_interval_s, settings.live_max_interval_s)
        self._book: DayBook | None = None
        self._journal: journal.Journal | None = None
        self._trading = False
        self._requests = 0
        self._limited = False
        self._previous: dict[str, float] = {}
        self._listed: dict[str, str] = {}
        self._ranked: list[str] = []
        self._due: dict[bool, datetime] = {}  # 是否為補滿組 → 下次時刻
        self._turn = 0
        self._last_state: tuple[str, str | None] | None = None

    # ---------------------------------------------------------------- 生命週期

    def start(self) -> bool:
        """拿不到鎖（同一份資料已有另一個程序在輪詢）時不啟動。"""
        if not self._acquire():
            log_event(_log, "WARNING", "live_already_running", "另一個程序正在輪詢盤中行情，這個程序不查詢")
            return False
        self._thread = threading.Thread(target=self._run, name="kstock-live", daemon=True)
        self._thread.start()
        return True

    def close(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)  # 進行中的請求最久 20 秒；daemon 執行緒不擋停機
        if self._thread is None or not self._thread.is_alive():
            self._release()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                wait = self.step()
            except Exception as exc:  # 輪詢執行緒不得因單次錯誤消失
                log_event(_log, "ERROR", "live_step_failed", f"{type(exc).__name__}: {exc}",
                          error_type=classify(exc), exc_info=exc)
                wait = self.settings.live_max_interval_s
            self._stop.wait(wait)
        self._release()

    def _acquire(self) -> bool:
        path = journal.folder(self.settings) / "live.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o640)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        self._lock_fd = fd
        return True

    def _release(self) -> None:
        with self._lock:
            if self._journal is not None:
                self._journal.close()
                self._journal = None
            fd, self._lock_fd = self._lock_fd, None
        if fd is not None:
            os.close(fd)
            self._source.close()

    # ---------------------------------------------------------------- 輪詢

    def _now(self) -> datetime:
        return now_taipei(self._clock)

    def step(self) -> float:
        """做一次決策，回傳多少秒後再呼叫。"""
        now = self._now()
        if self._book is None or self._book.day != now.date():
            self._open_day(now)
        if not self._in_session(now):
            if self._journal is not None:
                self._journal.close()  # 收盤入庫會壓縮留檔
                self._journal = None
            self._announce()
            return IDLE_CHECK_S
        if self._requests >= self.settings.live_daily_requests:
            self._hit_limit(now)
            return IDLE_CHECK_S
        plan = self._plan(now)
        due = {fill: self._throttle.ready_at(self._due.get(fill, now)) for fill in (False, True)
               if (plan.fill if fill else plan.priority)}
        if not due:
            return IDLE_CHECK_S
        fill = min(due, key=lambda k: (due[k], k))
        if due[fill] > now:
            # 名單隨時會變（切換標的、改自選），不睡過頭
            return min((due[fill] - now).total_seconds(), IDLE_CHECK_S)
        targets = plan.fill[self._turn % len(plan.fill)] if fill else plan.priority
        self._turn += fill
        self._request(targets, now)
        interval = self._throttle.interval(watching=bool(self._focus), fill=fill)
        # 來源慢到超過間隔時，回應後仍留一段空檔，不接連送
        self._due[fill] = max(now + timedelta(seconds=interval), self._now() + REST)
        return 0.0

    def _open_day(self, now: datetime) -> None:
        """換日或啟動：重播當日留檔，載入名單與昨收。"""
        day = now.date()
        restored = journal.restore(self.settings, day)
        trading = universe.is_trading_day(self._store, day)
        with self._lock:
            if self._journal is not None:
                self._journal.close()
            self._journal = None
            self._book, self._requests, self._limited = restored.book, restored.requests, False
            self._trading, self._due, self._turn = trading, {}, 0
            self._throttle = Throttle(self.settings.live_interval_s, self.settings.live_max_interval_s)
            self._previous = universe.previous_closes(self.settings, day) if trading else {}
            self._listed = universe.markets(self.settings) if trading else {}
            self._ranked = (
                universe.ranked_symbols(self.settings, day, self.settings.live_max_symbols) if trading else []
            )
        self._alerts.resolve(LIMIT_RULE, "mis", "新的一天，請求數重新計算")
        log_event(_log, "INFO", "live_day_opened", f"盤中行情 {day}：{'交易日' if trading else '休市'}",
                  trade_date=day, requests=restored.requests, broken_lines=restored.broken_lines)

    def _in_session(self, now: datetime) -> bool:
        return self._trading and POLL_FROM <= now.time() < POLL_UNTIL

    def _plan(self, now: datetime) -> universe.Plan:
        with self._lock:
            self._focus = {c: (s, until) for c, (s, until) in self._focus.items() if until > now}
            focus = [symbol for symbol, _ in self._focus.values()]
        return universe.make_plan(
            self._listed, focus, self._watched(), self._book.symbols, self._ranked, self.settings.live_max_symbols
        )

    def _request(self, targets: Sequence[universe.Target], now: datetime) -> None:
        if self._journal is None:
            self._journal = journal.Journal(journal.journal_path(self.settings, now.date()))
        self._throttle.sent(now)
        self._requests += 1
        started = time.monotonic()
        try:
            reply = self._source.fetch(targets, now)
        except KstockError as exc:
            elapsed = round((time.monotonic() - started) * 1000)
            self._journal.failure(now, elapsed, type(exc).__name__)
            paused = self._throttle.failed(self._now())
            log_event(_log, "WARNING" if paused else "INFO", "live_paused" if paused else "live_fetch_failed",
                      f"{exc}{'；連續失敗，暫停 5 分鐘' if paused else ''}", source="mis",
                      error_type=classify(exc), duration_ms=elapsed)
            self._announce()
            return
        elapsed = round((time.monotonic() - started) * 1000)
        with self._lock:
            before = self._book.as_of
            applied = self._book.apply(reply.snapshots)
            covered = max((s.time for s in reply.snapshots if s.time.date() == self._book.day), default=None)
        self._journal.success(now, elapsed, covered, applied)
        self._throttle.succeeded(fresh=self._book.as_of != before, source_interval_s=reply.min_interval_s)
        self._announce([s.symbol for s in applied.changed])

    def _hit_limit(self, now: datetime) -> None:
        if self._limited:
            return
        self._limited = True
        message = f"盤中行情到達每日 {self.settings.live_daily_requests} 次請求上限，今天停止查詢"
        log_event(_log, "WARNING", "live_daily_limit", message, source="mis", error_type=ErrorType.RATE_LIMITED,
                  trade_date=now.date())
        self._alerts.raise_alert(LIMIT_RULE, "mis", "yellow", message)
        self._announce()

    def _announce(self, symbols: Sequence[str] = ()) -> None:
        """推送有變動的代碼；沒有變動時只在狀態或原因改變才推。"""
        document = self.document(symbols)
        state = (document["status"]["state"], document["status"]["reason"])
        if symbols or state != self._last_state:
            self._last_state = state
            self._publish(document)

    # ---------------------------------------------------------------- 請求端

    def focus(self, client_id: str, symbol: str) -> None:
        with self._lock:
            self._focus[client_id] = (symbol, self._now() + FOCUS_TTL)

    def document(self, symbols: Iterable[str]) -> dict:
        """契約 `live_quotes`。"""
        now = self._now()
        with self._lock:
            quotes = [q for q in map(self._quote, dict.fromkeys(symbols)) if q is not None]
            return {"schema_version": 1, "status": self._status(now), "quotes": quotes[:MAX_QUOTES]}

    def today(self, symbol: str) -> list[Bar]:
        """記憶體中的當日 15 分K。"""
        with self._lock:
            return [] if self._book is None else self._book.bars(symbol)

    def _status(self, now: datetime) -> dict:
        as_of = None if self._book is None else self._book.as_of
        delay = None if as_of is None else max(0, int((now.replace(tzinfo=None) - as_of).total_seconds()))
        state, reason = self._state(now, as_of, delay)
        return {"state": state, "reason": reason, "as_of": None if as_of is None else _iso(as_of), "delay_s": delay}

    def _state(self, now: datetime, as_of: datetime | None, delay: int | None) -> tuple[str, str | None]:
        if not self._in_session(now) or (as_of is not None and as_of >= closing(now.date())):
            return "closed", None
        if self._limited:
            return "down", "daily_limit"
        paused = self._throttle.paused_until
        if paused is not None and now < paused:
            return "down", "failures"
        if delay is None:
            return "down", "starting"
        if delay > STALE_DELAY_S:
            return "down", "stale"
        return ("live" if delay <= LIVE_DELAY_S else "delayed"), None

    def _quote(self, symbol: str) -> dict | None:
        snapshot = None if self._book is None else self._book.snapshot(symbol)
        if snapshot is None:
            return None
        bars = self._book.bars(symbol)
        return {
            "symbol": symbol,
            "date": snapshot.time.date().isoformat(),
            "time": _iso(snapshot.time),
            "open": snapshot.open,
            "high": snapshot.high,
            "low": snapshot.low,
            "close": self._book.price(symbol),
            "base": snapshot.base,
            "prev_close": self._previous.get(symbol),
            "volume_shares": snapshot.volume_shares,
            "bar": bar_document(bars[-1]) if bars else None,
        }


def bar_document(bar: Bar) -> dict:
    return {
        "time": bar.time.strftime("%Y-%m-%dT%H:%M"),
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "volume_shares": bar.volume_shares,
        "complete": bar.complete,
    }


def _iso(moment: datetime) -> str:
    return moment.replace(tzinfo=TAIPEI).isoformat()
