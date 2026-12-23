"""回測：可用模板、送出背景工作、查詢工作狀態（`kstock.backtest`）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response

from kstock.backtest.jobs import BacktestQueue, QueueFull
from kstock.backtest.spec import SpecError, check_spec
from kstock.backtest.templates import TEMPLATES
from kstock.obs import current_context
from kstock.server.data import read_symbol
from kstock.server.models import ErrorBody, StrategiesResponse
from kstock.server.responses import NOT_MODIFIED, cached, dumps, error, errors, uncached
from kstock.server.routers.common import AppSettings, require_data_version
from kstock.userstate import BacktestJob, StrategySpec, UserStateStore

router = APIRouter(prefix="/api/v2", tags=["backtest"])

JobIdPath = Annotated[str, Path(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]
_QUEUE_FULL = {429: {"model": ErrorBody, "description": "回測佇列已滿"}}


def _store(request: Request) -> UserStateStore:
    return request.app.state.user_store


def _queue(request: Request) -> BacktestQueue:
    return request.app.state.backtest_queue


Store = Annotated[UserStateStore, Depends(_store)]
Queue = Annotated[BacktestQueue, Depends(_queue)]


@router.get("/strategies", response_model=StrategiesResponse, responses={**errors(), **NOT_MODIFIED})
def list_strategies(request: Request, settings: AppSettings) -> Response:
    templates = []
    for template in TEMPLATES.values():
        definition = template.definition(settings.contracts_dir)
        templates.append(
            {
                "id": template.id,
                "title": template.title,
                "description": definition["description"],
                "params_schema": template.params_schema(settings.contracts_dir),
            }
        )
    return cached(request, dumps({"schema_version": 1, "templates": templates}))


@router.post(
    "/backtests",
    status_code=202,
    response_model=BacktestJob,
    responses={**errors(404, 413, 415, 422, 503), **_QUEUE_FULL},
)
def submit_backtest(spec: StrategySpec, settings: AppSettings, queue: Queue) -> Response:
    try:
        check_spec(spec, settings.contracts_dir)
    except SpecError as exc:
        return error(422, [{"loc": ["body", *exc.loc], "msg": exc.reason, "type": "value_error"}])
    version = require_data_version(settings)
    if read_symbol(settings, "daily", spec.symbol, ["date"]).is_empty():
        raise HTTPException(404, f"symbol {spec.symbol} 不存在")
    try:
        run = queue.submit(spec, data_version=version, request_id=current_context().get("request_id"))
    except QueueFull as exc:
        raise HTTPException(429, str(exc)) from None
    return uncached(run.to_job().to_contract(), 202)


@router.get("/backtests/{job_id}", response_model=BacktestJob, responses=errors(404, 422))
def get_backtest(job_id: JobIdPath, store: Store) -> Response:
    run = store.get_backtest_run(job_id)
    if run is None:
        raise HTTPException(404, "查無資料")
    return uncached(run.to_job().to_contract())
