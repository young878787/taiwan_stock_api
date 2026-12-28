"""系統狀態、工作紀錄、告警、日誌查詢與 `/metrics`（D11、D12）。一律 `no-store`。

燈號總覽所有登入者都能看；其餘只限管理者。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from kstock.obs import get_logger, log_event
from kstock.obs.alerts import AlertStore
from kstock.obs.health import HealthSnapshot, evaluate, load_freshness_rules
from kstock.obs.metrics import MetricsRegistry, registry
from kstock.server.auth.router import require_admin
from kstock.server.middleware import latency, seen_routes
from kstock.server.models import (
    AlertsResponse,
    JobRunsResponse,
    JobState,
    LogCategory,
    LogEvent,
    LogLevel,
    LogsResponse,
    SystemStatus,
)
from kstock.server.responses import NO_STORE, errors, uncached
from kstock.server.routers.common import AppSettings
from kstock.server.sources import SystemSource

router = APIRouter(tags=["system"])
_ADMIN = [Depends(require_admin)]
JobQuery = Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]*$")]

JOBS_LIMIT = 1000
ALERTS_LIMIT = 500
_TAIPEI = ZoneInfo("Asia/Taipei")
_PROMETHEUS = "text/plain; version=0.0.4; charset=utf-8"
_log = get_logger("api", "system")


def _source(request: Request) -> SystemSource:
    return request.app.state.system_source


Source = Annotated[SystemSource, Depends(_source)]
SinceQuery = Annotated[str | None, Query(description="日期 YYYY-MM-DD 或 ISO 8601 時間（未帶時區視為台北）")]


def _since(value: str | None) -> date | datetime | None:
    if value is None:
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        moment = datetime.fromisoformat(value)
    except ValueError:
        detail = {"loc": ("query", "since"), "msg": "需為 ISO 8601 日期或時間", "type": "value_error"}
        raise RequestValidationError([detail]) from None
    return moment if moment.tzinfo else moment.replace(tzinfo=_TAIPEI)


@router.get("/api/v2/system/status", response_model=SystemStatus, responses=errors())
def get_status(request: Request, settings: AppSettings, source: Source) -> Response:
    """燈號總覽；判定規則唯一來源為 `kstock.obs.health`。"""
    rules = load_freshness_rules(settings.contracts_dir)
    # 登入已由中介層各自驗證；同時到達的請求只共用這一份健康快照
    snapshot: HealthSnapshot = request.app.state.status_build.run(source.snapshot)
    return uncached(evaluate(snapshot, rules).to_status())


@router.get("/api/v2/system/jobs", dependencies=_ADMIN, response_model=JobRunsResponse, responses=errors(422))
def get_jobs(
    source: Source,
    since: SinceQuery = None,
    state: JobState | None = None,
    job: JobQuery = None,
) -> Response:
    """工作執行紀錄，新到舊（最多 1000 筆）。"""
    return uncached({"runs": source.job_runs(since=_since(since), state=state, job=job, limit=JOBS_LIMIT)})


@router.get("/api/v2/system/alerts", dependencies=_ADMIN, response_model=AlertsResponse, responses=errors(422))
def get_alerts(settings: AppSettings, open: bool = False) -> Response:
    """告警，新到舊（最多 500 筆）；`open=true` 只回未解除者。"""
    store = AlertStore(settings)
    return uncached({"alerts": store.list(open_only=open, limit=ALERTS_LIMIT)})


@router.get("/api/v2/system/logs", dependencies=_ADMIN, response_model=LogsResponse, responses=errors(422))
def get_logs(
    source: Source,
    run_id: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9._-]{1,128}$")] = None,
    job: JobQuery = None,
    category: LogCategory | None = None,
    level: LogLevel | None = None,
    since: SinceQuery = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> Response:
    """日誌事件由舊到新；超過 `limit` 保留最新的部分。"""
    events, truncated = source.log_events(
        run_id=run_id, job=job, category=category, level=level, since=_since(since), limit=limit
    )
    valid = []
    for event in events:
        try:
            LogEvent.model_validate(event)
        except ValidationError:
            continue
        valid.append(event)
    if len(valid) < len(events):
        log_event(_log, "WARNING", "log_events_dropped", "有日誌事件不合契約，未回傳", rows=len(events) - len(valid))
    return uncached({"events": valid, "truncated": truncated})


def _snapshot_metrics(snapshot: HealthSnapshot) -> str:
    """採集端的現況（每次重建，不留過期的標籤）。"""
    gauges = MetricsRegistry()
    plain = (
        ("heartbeat_age_s", "collector 最後心跳距今秒數", snapshot.heartbeat_age_s),
        ("disk_free_gb", "資料磁碟剩餘空間", snapshot.disk_free_gb),
        ("quarantine_open", "未處理的隔離批次", snapshot.quarantine_open),
        ("quality_mismatch", "次日校驗的官方更正件數", snapshot.quality_mismatch),
    )
    for name, help_text, value in plain:
        if value is not None:
            gauges.gauge(name, help_text).set(value)
    lag = gauges.gauge("freshness_lag_days", "各表落後的交易日數", ("table",))
    for table in snapshot.tables:
        if table.lag_trading_days is not None:
            lag.set(table.lag_trading_days, table=table.table)
    for attribute, name in (("last_success_at", "job_last_success"), ("last_failure_at", "job_last_failure")):
        stamps = gauges.gauge(name, f"各工作{'成功' if 'success' in name else '失敗'}的最後時間（Unix 秒）", ("job",))
        for job in snapshot.jobs:
            if moment := getattr(job, attribute):
                stamps.set(moment.timestamp(), job=job.job)
    return gauges.render()


@router.get(
    "/metrics",
    dependencies=_ADMIN,
    response_class=Response,
    responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}, **errors()},
)
def get_metrics(source: Source) -> Response:
    """Prometheus 文字格式：本程序的請求指標，加上採集端現況。"""
    p95 = registry.gauge("api_latency_p95_ms", "各路由最近請求的 p95 耗時（毫秒）", ("route",))
    for route in sorted(seen_routes):
        p95.set(latency.quantile(0.95, route=route), route=route)
    text = registry.render()
    snapshot = None
    try:
        snapshot = source.snapshot()
    except Exception as exc:  # 採集端資料壞掉不該讓請求指標也消失
        log_event(_log, "ERROR", "snapshot_failed", f"{type(exc).__name__}: {exc}", exc_info=exc)
    if snapshot is not None:
        text += _snapshot_metrics(snapshot)
    return Response(text, media_type=_PROMETHEUS, headers={"Cache-Control": NO_STORE})
