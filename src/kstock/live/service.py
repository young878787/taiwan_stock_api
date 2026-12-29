"""盤中輪詢服務：單一背景執行緒，跟著 API 程序啟動與停止。

有人在看才查：名單只來自有效訂閱（`kstock.live.demand`），全部失效就不送請求。
收盤後到 `prices` 截止前，官方日K 還沒入庫的標的有人看時補查一次收盤行情，只更新報價（ADR 0021）。
`step()` 是一次決策（查或不查、多久後再來），時間由 `clock` 提供，測試用假時鐘逐步推進。
當日狀態可由留檔完整重建，所以程序重啟不需要另外存狀態。
"""

from __future__ import annotations

import fcntl
import os
import threading
import time
from collections.abc import Callable, Collection, Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Protocol

from kstock.adapters.intraday.mis import MAX_BATCH, MisClient, MisReply
from kstock.config.settings import Settings
from kstock.live import journal, universe
from kstock.live.bars import Bar, DayBook
from kstock.live.demand import Demand, Members, Planner, Subscription, Subscriptions, Target
from kstock.live.session import CATCH_UP_UNTIL, POLL_FROM, POLL_UNTIL, closing
from kstock.live.throttle import Throttle
from kstock.obs import TAIPEI, Clock, ErrorType, KstockError, classify, get_logger, log_event, now_taipei
from kstock.obs.alerts import AlertStore
from kstock.storage.parquet import ParquetStore

REST = timedelta(seconds=5)  # 收到回應後至少隔多久才送下一次
IDLE_CHECK_S = 30.0  # 非盤中或沒有人在看時，多久檢查一次；新訂閱會提早喚醒
SOURCE_LAG = timedelta(minutes=2)  # 個股資料最多落後來源產生時刻多久（實測 30～90 秒，取寬）
LIVE_DELAY_S = 20  # 落後在此之內標「即時」：來源 5 秒快照加上一輪輪詢
STALE_DELAY_S = 300  # 超過就標「中斷」
MAX_QUOTES = 100  # 契約 live_quotes 的上限
LIMIT_RULE = "live_daily_limit"
_log = get_logger("api", "live")


class Source(Protocol):
    def fetch(self, targets: Sequence[Target], at: datetime) -> MisReply: ...

    def close(self) -> None: ...


class LiveService:
    def __init__(
        self,
        settings: Settings,
        *,
        members: Members,  # 依（帳號, 清單）查成員；別人的與不存在的不在結果裡
        publish: Callable[[dict], None],
        source: Source | None = None,
        clock: Clock | None = None,
        alerts: AlertStore | None = None,
        batch: int = MAX_BATCH,
    ) -> None:
        self.settings = settings
        self._members = members
        self._batch = batch
        self._publish = publish
        self._source = source or MisClient(settings)
        self._clock = clock
        self._alerts = alerts or AlertStore(settings)
        self._store = ParquetStore(settings_=settings)
        self._lock = threading.Lock()  # 保護 book、subscriptions；輪詢執行緒與請求執行緒共用
        self._subscriptions = Subscriptions()
        self._stop = threading.Event()
        self._wake = threading.Event()  # 需求改變或要停止：提早結束等待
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
        self._planner: Planner | None = None
        self._closed: set[str] = set()  # 收盤後已補查完的代碼
        self._due: datetime | None = None  # 下次最早可送出的時刻；沒有人看的期間也保留
        self._resuming = True  # 剛開始有人看，還沒拿到新的行情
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
        self._wake.set()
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
            self._wake.wait(wait)
            self._wake.clear()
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
            self._close_journal()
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
        in_session = self._in_session(now)
        if not in_session:
            self._close_journal()  # 收盤入庫會壓縮留檔
            self._announce()
            if not self._catching_up(now):
                return IDLE_CHECK_S
        if self._requests >= self.settings.live_daily_requests:
            self._hit_limit(now)
            return IDLE_CHECK_S
        with self._lock:
            demand = self._subscriptions.active(now)
            if demand is None:
                self._resuming = True
        if demand is None:
            return IDLE_CHECK_S
        ready = self._throttle.ready_at(max(self._due or now, now))
        if ready > now:
            return min((ready - now).total_seconds(), IDLE_CHECK_S)
        targets = self._targets(demand, now, in_session)
        if not targets:
            return IDLE_CHECK_S
        try:
            focused = len(demand.focused & {symbol for symbol, _ in targets})
            self._request(targets, now, journal.Batch(len(targets), focused, after_close=not in_session))
        finally:  # 中途出錯也要隔開，否則新訂閱的喚醒會造成連續請求
            if not in_session:
                self._close_journal()
            # 來源慢到超過間隔時，回應後仍留一段空檔，不接連送
            self._due = max(now + timedelta(seconds=self._throttle.interval()), self._now() + REST)
        return 0.0

    def _open_day(self, now: datetime) -> None:
        """換日或啟動：重播當日留檔，載入名單與昨收。"""
        day = now.date()
        restored = journal.restore(self.settings, day)
        trading = universe.is_trading_day(self._store, day)
        with self._lock:
            self._close_journal()
            self._closed = set(restored.closed)
            self._book, self._requests, self._limited = restored.book, restored.requests, False
            self._trading, self._due, self._resuming = trading, None, True
            self._throttle = Throttle(self.settings.live_interval_s, self.settings.live_max_interval_s)
            self._previous = universe.previous_closes(self.settings, day) if trading else {}
            self._listed = universe.markets(self.settings) if trading else {}
            self._planner = Planner(self._listed, limit=self.settings.live_max_symbols, batch=self._batch)
        self._alerts.resolve(LIMIT_RULE, "mis", "新的一天，請求數重新計算")
        log_event(_log, "INFO", "live_day_opened", f"盤中行情 {day}：{'交易日' if trading else '休市'}",
                  trade_date=day, requests=restored.requests, broken_lines=restored.broken_lines)

    def _close_journal(self) -> None:
        if self._journal is not None:
            self._journal.close()
            self._journal = None

    def _in_session(self, now: datetime) -> bool:
        return self._trading and POLL_FROM <= now.time() < POLL_UNTIL

    def _catching_up(self, now: datetime) -> bool:
        return self._trading and POLL_UNTIL <= now.time() < CATCH_UP_UNTIL

    def _targets(self, demand: Demand, now: datetime, in_session: bool) -> list[Target]:
        """這一輪要查的標的。清單成員只在這裡讀一次，不沿用上一輪的。"""
        members = self._members(demand.lists) if demand.lists else {}
        if in_session:
            return self._planner.next_batch(demand, members)
        wanted = {s for symbols in (demand.focused, *members.values()) for s in symbols}
        missing = {s: self._listed[s] for s in wanted if s in self._listed and not self._has_close(s, now.date())}
        if not missing:
            return []
        # 上市與上櫃分別入庫；正本每次重讀，所以入庫後的下一輪就不查
        settled = universe.settled_markets(self._store, now.date())
        missing = {s: market for s, market in missing.items() if market not in settled}
        return Planner(missing, limit=self.settings.live_max_symbols, batch=self._batch).next_batch(demand, members)

    def _has_close(self, symbol: str, day: date) -> bool:
        if symbol in self._closed:
            return True
        snapshot = self._book.snapshot(symbol)  # 暫緩收盤的個股過了 13:30 仍在試撮，還沒有成交價
        return snapshot is not None and snapshot.time >= closing(day) and snapshot.price is not None

    def _request(self, targets: Sequence[Target], now: datetime, batch: journal.Batch) -> None:
        if self._journal is None:
            self._journal = journal.Journal(journal.journal_path(self.settings, now.date()))
        self._throttle.sent(now)
        self._requests += 1
        started = time.monotonic()
        try:
            reply = self._source.fetch(targets, now)
        except KstockError as exc:
            elapsed = round((time.monotonic() - started) * 1000)
            self._journal.failure(now, elapsed, type(exc).__name__, classify(exc), batch)
            paused = self._throttle.failed(self._now())
            log_event(_log, "WARNING" if paused else "INFO", "live_paused" if paused else "live_fetch_failed",
                      f"{exc}{'；連續失敗，暫停 5 分鐘' if paused else ''}", source="mis",
                      error_type=classify(exc), duration_ms=elapsed)
            self._announce()
            return
        elapsed = round((time.monotonic() - started) * 1000)
        with self._lock:
            before = self._book.as_of
            covered = coverage(reply, self._book.day)
            applied = (self._book.close if batch.after_close else self._book.apply)(reply.snapshots, covered)
            closed = finished(reply, targets, self._book.day) if batch.after_close else []
            self._closed.update(closed)
            if covered is not None:
                self._resuming = False
            asked = self._subscriptions.answered([s.symbol for s in applied.changed] + list(applied.seen))
        opened = datetime.combine(now.date(), POLL_FROM, now.tzinfo)  # 開盤前就開著的頁面從開始查詢算起
        waits = [(self._now() - max(at, opened)).total_seconds() for at in asked]
        self._journal.success(now, elapsed, covered, applied, batch, waits, closed)
        self._throttle.succeeded(fresh=self._book.as_of != before, source_interval_s=reply.min_interval_s)
        changed = [s.symbol for s in applied.changed]
        self._announce(changed, [*changed, *applied.seen])

    def _hit_limit(self, now: datetime) -> None:
        if self._limited:
            return
        self._limited = True
        message = f"盤中行情到達每日 {self.settings.live_daily_requests} 次請求上限，今天停止查詢"
        log_event(_log, "WARNING", "live_daily_limit", message, source="mis", error_type=ErrorType.RATE_LIMITED,
                  trade_date=now.date())
        self._alerts.raise_alert(LIMIT_RULE, "mis", "yellow", message)
        self._announce()

    def _announce(self, changed: Sequence[str] = (), covered: Sequence[str] = ()) -> None:
        """推送有變動的行情與這一輪確認過的代碼；都沒有時只在狀態或原因改變才推。"""
        document = self._document(changed, covered)
        state = (document["status"]["state"], document["status"]["reason"])
        if covered or state != self._last_state:
            self._last_state = state
            self._publish(document)

    # ---------------------------------------------------------------- 請求端

    def focus(self, user_id: str, client_id: str, symbol: str, watchlist_id: str | None = None) -> None:
        """回報一個頁面正在看的標的與自選清單。需求改變才喚醒排程；何時送出仍由節流決定。"""
        wanted = Subscription(symbol, None if watchlist_id is None else watchlist_id.lower())
        with self._lock:
            changed = self._subscriptions.renew(user_id, client_id, wanted, self._now())
        if changed:
            self._wake.set()

    def document(self, symbols: Iterable[str]) -> dict:
        """契約 `live_quotes`；只讀記憶體。"""
        wanted = list(dict.fromkeys(symbols))
        return self._document(wanted, wanted)

    def _document(self, symbols: Sequence[str], covered: Sequence[str]) -> dict:
        now = self._now()
        with self._lock:
            quotes = [q for q in map(self._quote, symbols) if q is not None]
            confirmed = {} if self._book is None else {s: at for s in covered if (at := self._book.covered(s)) is not None}
            return {
                "schema_version": 1,
                "status": self._status(now),
                "quotes": quotes[:MAX_QUOTES],
                "covered": {s: _iso(at) for s, at in list(confirmed.items())[:MAX_QUOTES]},
            }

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
        if delay is None or (self._resuming and delay > STALE_DELAY_S):
            return "down", "starting"  # 沒有人看的期間不查，舊的時刻不代表來源中斷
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


def coverage(reply: MisReply, day: date) -> datetime | None:
    """這個回應涵蓋到的時刻。

    取其中最新的快照時間；整批都是冷門股時它會停在最後一筆成交，改用來源產生內容的時刻扣掉已知的落後。
    後者一律早於收盤：是否看到收盤只認真正的收盤快照。
    """
    times = [s.time for s in reply.snapshots if s.time.date() == day]
    if times and reply.generated_at is not None and reply.generated_at.date() == day:
        times.append(min(reply.generated_at - SOURCE_LAG, closing(day) - timedelta(seconds=1)))
    return max(times, default=None)


def finished(reply: MisReply, targets: Collection[Target], day: date) -> list[str]:
    """收盤後補查完、不必再查的代碼。

    來源內容已晚於收盤時，這一批都算查完：沒有收盤成交或停牌的標的，再查也不會變。
    來源快取送回收盤前的內容時，只有帶收盤快照的才算。
    """
    if reply.generated_at is None or reply.generated_at - SOURCE_LAG >= closing(day):
        return [symbol for symbol, _ in targets]
    return [s.symbol for s in reply.snapshots if s.time >= closing(day) and s.price is not None]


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
