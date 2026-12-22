"""常駐採集服務測試共用：假時鐘、假工作、手動執行器、交易日曆（模組名唯一）。"""

from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

import polars as pl

from conftest import make_daily_bars
from kstock.config.settings import PROJECT_ROOT, Settings
from kstock.daemon.jobspec import load_jobs
from kstock.daemon.runstore import RunStore
from kstock.daemon.service import Service
from kstock.ingest.job import JobResult
from kstock.obs import TAIPEI, opsdb
from kstock.storage.parquet import ParquetStore

CONTRACTS = PROJECT_ROOT / "contracts"
JOB_NAMES = tuple(load_jobs(CONTRACTS))

# 2026-12-21（一）～2026-12-25（五）
MON, TUE, WED, THU, FRI = (date(2026, 12, d) for d in range(21, 26))
SAT, SUN = date(2026, 12, 26), date(2026, 12, 27)


def at(day: date, clock: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(clock), tzinfo=TAIPEI)


@contextmanager
def no_fsync():
    """排程測試不驗證斷電耐久性：關掉 SQLite 的 fsync，模擬多天的迴圈才跑得快。"""
    real = opsdb.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.execute("PRAGMA synchronous=OFF")
        return conn

    with patch.object(opsdb, "connect", connect):
        yield


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


def make_settings(tmp_path: Path, **kwargs) -> Settings:
    kwargs.setdefault("contracts_dir", CONTRACTS)
    return Settings(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        log_dir=tmp_path / "logs",
        run_dir=tmp_path / "run",
        finmind_token="secret-finmind-token",
        alert_webhook="",
        **kwargs,
    )


def write_daily(settings: Settings, *days: date) -> None:
    ParquetStore(settings_=settings).write_normalized(
        "daily", make_daily_bars(dates=[d.isoformat() for d in days], prices=[100.0] * len(days))
    )


def write_calendar(settings: Settings, days: dict[date, bool]) -> None:
    ParquetStore(settings_=settings).write_normalized(
        "calendar",
        pl.DataFrame(
            {
                "date": list(days),
                "is_trading_day": list(days.values()),
                "market": ["TSE"] * len(days),
                "note": [None] * len(days),
                "source": ["twse"] * len(days),
            },
            schema_overrides={"note": pl.Utf8},
        ),
    )


class FakeJobs:
    """假工作：記錄呼叫；`script[job]` 的項目依序消耗（例外就 raise、其他當回傳值），用完一律成功。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, date]] = []
        self.contexts: list = []
        self.script: dict[str, list] = {}

    def registry(self) -> dict:
        return {name: self._job(name) for name in JOB_NAMES}

    def _job(self, name):
        def run(ctx):
            self.calls.append((name, ctx.trade_date))
            self.contexts.append(ctx)
            queue = self.script.get(name)
            outcome = queue.pop(0) if queue else JobResult(rows=10)
            if callable(outcome) and not isinstance(outcome, BaseException):
                outcome = outcome(ctx)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        return run

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def of(self, name: str) -> list[date]:
        return [day for job, day in self.calls if job == name]


def inline_runner(fn) -> Future:
    """同步執行：`step()` 之內就完成，測試結果決定性。"""
    future: Future = Future()
    try:
        future.set_result(fn())
    except BaseException as exc:
        future.set_exception(exc)
    return future


class ManualRunner:
    """指定的工作不自動完成，由測試呼叫 `finish`；其餘同步執行。"""

    def __init__(self, *hold: str) -> None:
        self.hold = set(hold)
        self.held: list[tuple[str, Future, object]] = []

    def __call__(self, fn) -> Future:
        if fn.job not in self.hold:
            return inline_runner(fn)
        future: Future = Future()
        self.held.append((fn.job, future, fn))
        return future

    def finish(self, job: str) -> None:
        for index, (name, future, fn) in enumerate(self.held):
            if name == job:
                del self.held[index]
                try:
                    future.set_result(fn())
                except BaseException as exc:
                    future.set_exception(exc)
                return
        raise AssertionError(f"{job} 沒有在執行中：{[h[0] for h in self.held]}")


class Harness:
    def __init__(self, tmp_path: Path, start: datetime, *, runner=inline_runner, settings=None, **kwargs) -> None:
        self.settings = settings or make_settings(tmp_path)
        self.clock = FakeClock(start)
        self.jobs = FakeJobs()
        self.runner = runner
        self.kwargs = kwargs
        self.service = self.new_service()

    def new_service(self) -> Service:
        """同一份資料目錄開一個新的 daemon（模擬重啟）。"""
        return Service(self.settings, self.jobs.registry(), clock=self.clock, runner=self.runner, **self.kwargs)

    def start(self) -> None:
        with no_fsync():
            self.service.startup()
            self.service.step()

    def restart(self) -> None:
        self.service = self.new_service()
        self.start()

    def run_until(self, end: datetime, *, minutes: int = 5) -> None:
        with no_fsync():
            while self.clock.now < end:
                self.clock.now = min(self.clock.now + timedelta(minutes=minutes), end)
                self.service.step()

    @property
    def store(self) -> RunStore:
        return RunStore.from_settings(self.settings, readonly=True, clock=self.clock)

    def rows(self, job: str | None = None) -> list[dict]:
        """舊到新。"""
        return list(reversed(self.store.list_runs(job=job)))

    def states(self, job: str) -> list[tuple[str | None, str]]:
        return [(row["trade_date"], row["state"]) for row in self.rows(job)]
