"""蒐集燈號判定要的快照（API、`kstock.ops`、daemon 健康檢查共用）。只讀，不建立任何檔案。

用法::

    report = evaluate(build_snapshot(settings, now), load_freshness_rules(settings.contracts_dir))
"""

from __future__ import annotations

from datetime import datetime, timedelta

from kstock.config.settings import Settings
from kstock.daemon.calendar_view import CalendarView, latest_date
from kstock.daemon.jobspec import load_jobs
from kstock.daemon.runstore import RunStore
from kstock.db import DatabaseUnavailable
from kstock.obs import get_logger, log_event, now_taipei
from kstock.obs.alerts import AlertStore
from kstock.obs.health import HealthSnapshot, TableFreshness, load_freshness_rules
from kstock.obs.retention import disk_free_gb
from kstock.storage.parquet import ParquetStore

_LOG = get_logger("scheduler", "status")


def _data_version(store: ParquetStore) -> str | None:
    try:
        return store.data_version()
    except Exception as exc:  # 壞掉的分割檔不該讓整個狀態頁失效
        log_event(_LOG, "ERROR", "data_version_failed", f"{type(exc).__name__}: {exc}", exc_info=exc)
        return None


def build_snapshot(settings: Settings, now: datetime) -> HealthSnapshot:
    """資料庫連不上時仍回報行情檔與磁碟的現況，並帶上 `database_error`。"""
    now = now_taipei(lambda: now)
    today = now.date()
    store = ParquetStore(settings_=settings)
    runs = RunStore(settings, clock=lambda: now)
    try:
        heartbeat = runs.heartbeat_at()
        state = {
            "heartbeat_age_s": None if heartbeat is None else max((now - heartbeat).total_seconds(), 0.0),
            "jobs": tuple(runs.job_statuses(load_jobs(settings.contracts_dir))),
            "quality_mismatch": int(runs.get_state("quality_mismatch") or 0),
            "rate_limited_1h": runs.rate_limited_since(now - timedelta(hours=1)),
            "open_alerts": AlertStore(settings).open_count(),
        }
        holidays = runs.observed_holidays()
    except DatabaseUnavailable as exc:
        state, holidays = {"database_error": str(exc)}, set()
    calendar = CalendarView(store, closed=holidays)
    expected = calendar.last_trading_day(today)
    tables = []
    for table in load_freshness_rules(settings.contracts_dir):
        last = latest_date(store, table)
        lag = None if last is None or expected is None else calendar.count_trading_days(last, expected)
        tables.append(TableFreshness(table, last, lag))
    return HealthSnapshot(
        now=now,
        is_trading_day=calendar.is_trading_day(today),
        expected_trading_day=expected,
        tables=tuple(tables),
        quarantine_open=len(store.list_quarantine()),
        disk_free_gb=disk_free_gb(settings.data_dir),
        data_version=_data_version(store),
        **state,
    )
