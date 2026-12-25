"""回測：積木目錄、送出、歷史紀錄、進度、交易明細。計算在獨立的回測服務，這裡只讀寫資料庫裡的佇列。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response

from kstock.backtest.blocks.check import FILE_NAME, SpecError, label, resolve, spec_hash
from kstock.backtest.optimize.space import optimization_hash, resolve_optimization
from kstock.config.settings import Settings
from kstock.obs import current_context
from kstock.server.models import ErrorBody
from kstock.server.responses import NOT_MODIFIED, cached, error, errors, uncached
from kstock.server.routers.common import AppSettings, require
from kstock.server.routers.user.shared import DELETE_ERRORS, Store, deleted
from kstock.storage.market_read import market_snapshot
from kstock.userstate.backtests.catalog import StrategyCatalog
from kstock.userstate.backtests.job import BacktestJobV2, BacktestList, BacktestUpdate
from kstock.userstate.backtests.result import BacktestTrades
from kstock.userstate.backtests.runs import RunActive, TooManyRuns, UserRuns
from kstock.userstate.backtests.spec import OptimizeSpec, StrategySpecV2

router = APIRouter(prefix="/api/v2", tags=["backtest"])

JobIdPath = Annotated[str, Path(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]
SymbolQuery = Annotated[str | None, Query(pattern=r"^[0-9]{4}[0-9A-Z]{0,2}$")]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
SUBMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"model": BacktestJobV2, "description": "相同設定、相同資料版本已有工作，直接回傳"},
    **errors(413, 415, 422, 503),
    429: {"model": ErrorBody, "description": "排隊中的工作已達上限"},
}
_ACTIVE = {409: {"model": ErrorBody, "description": "工作目前的狀態不允許這個操作"}}


def _job(runs: UserRuns, job_id: str) -> dict[str, Any]:
    job = runs.get(job_id)
    if job is None:
        raise HTTPException(404, "查無資料")
    return job


def spec_errors(exc: SpecError, *prefix: str) -> Response:
    return error(422, [{"loc": ["body", *prefix, *exc.loc], "msg": exc.reason, "type": "value_error"}])


def data_version(settings: Settings, spec: dict[str, Any]) -> str:
    """目前的資料版本；指定的代碼不存在時當場擋下，不必等到排隊執行。"""
    with market_snapshot(settings) as market:
        version = require(market.data_version)
        symbols = spec["universe"]["params"].get("symbols", [])
        if missing := [symbol for symbol in symbols if not market.exists(symbol)]:
            raise SpecError(("universe", "params", "symbols"), f"沒有這些代碼的日K資料：{'、'.join(missing)}")
    return version


def enqueue(store: Store, kind: str, spec: dict[str, Any], *, name: str, digest: str, version: str) -> Response:
    try:
        job_id, created = store.backtests.submit(
            kind, spec, name=name, spec_hash=digest, data_version=version, request_id=current_context().get("request_id")
        )
    except TooManyRuns as exc:
        raise HTTPException(429, str(exc)) from None
    return uncached(_job(store.backtests, job_id), 202 if created else 200)


@router.get("/strategies", response_model=StrategyCatalog, responses={**errors(), **NOT_MODIFIED})
def list_strategies(request: Request, settings: AppSettings) -> Response:
    """積木目錄：每個積木的參數、用到的欄位與最早成交時點。"""
    return cached(request, (settings.contracts_dir / FILE_NAME).read_bytes())


@router.post("/backtests", status_code=202, response_model=BacktestJobV2, responses=SUBMIT_RESPONSES)
def submit_backtest(spec: StrategySpecV2, settings: AppSettings, store: Store) -> Response:
    try:
        resolved = resolve(spec, settings.contracts_dir)
        version = data_version(settings, resolved)
    except SpecError as exc:
        return spec_errors(exc)
    return enqueue(store, "backtest", resolved, name=spec.name, digest=spec_hash(resolved), version=version)


@router.post("/optimizations", status_code=202, response_model=BacktestJobV2, responses=SUBMIT_RESPONSES)
def submit_optimization(spec: OptimizeSpec, settings: AppSettings, store: Store) -> Response:
    """參數最佳化：進度、取消、結果與刪除共用 /backtests/{job_id}。"""
    try:
        resolved = resolve_optimization(spec, settings.contracts_dir)
    except SpecError as exc:
        return spec_errors(exc)
    try:
        version = data_version(settings, resolved["base"])
    except SpecError as exc:
        return spec_errors(exc, "base")
    return enqueue(store, "optimization", resolved, name=spec.base.name, digest=optimization_hash(resolved), version=version)


@router.get("/backtests", response_model=BacktestList, responses=errors(422))
def list_backtests(
    settings: AppSettings, store: Store, offset: Offset = 0, limit: Annotated[int, Query(ge=1, le=100)] = 50
) -> Response:
    total, rows = store.backtests.list(offset=offset, limit=limit)
    items = []
    for row in rows:
        spec = row.pop("spec")
        base = spec["base"] if row["kind"] == "optimization" else spec
        items.append({**row, "label": label(base, settings.contracts_dir), "period": base["period"]})
    end = offset + len(items)
    return uncached({"total": total, "next_offset": end if end < total else None, "items": items})


@router.get("/backtests/{job_id}", response_model=BacktestJobV2, responses=errors(404, 422))
def get_backtest(job_id: JobIdPath, store: Store) -> Response:
    return uncached(_job(store.backtests, job_id))


@router.patch("/backtests/{job_id}", response_model=BacktestJobV2, responses=errors(404, 413, 415, 422))
def update_backtest(job_id: JobIdPath, change: BacktestUpdate, store: Store) -> Response:
    """改名稱或釘選；釘選的紀錄不會被自動清除。"""
    store.backtests.update(job_id, name=change.name, pinned=change.pinned)
    return uncached(_job(store.backtests, job_id))


@router.get("/backtests/{job_id}/trades", response_model=BacktestTrades, responses=errors(404, 422))
def get_backtest_trades(
    job_id: JobIdPath,
    store: Store,
    symbol: SymbolQuery = None,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=5000)] = 500,
) -> Response:
    """交易明細，依買進日排序；尚未完成或第一版的紀錄沒有明細，回空清單。"""
    exists, columns = store.backtests.trades(job_id)
    if not exists:
        raise HTTPException(404, "查無資料")
    columns = columns or {}
    count = len(columns.get("id", []))
    rows = [i for i in range(count) if symbol is None or columns["symbol"][i] == symbol]
    items = [{name: values[i] for name, values in columns.items()} for i in rows[offset : offset + limit]]
    return uncached({"job_id": job_id.lower(), "total": len(rows), "offset": offset, "limit": limit, "items": items})


@router.post(
    "/backtests/{job_id}/cancel", status_code=202, response_model=BacktestJobV2, responses={**errors(404, 422), **_ACTIVE}
)
def cancel_backtest(job_id: JobIdPath, store: Store) -> Response:
    """排隊中的立即取消；執行中的在下一個檢查點停下，最佳化會保留已完成的組合。"""
    try:
        store.backtests.cancel(job_id)
    except RunActive as exc:
        raise HTTPException(409, str(exc)) from None
    return uncached(_job(store.backtests, job_id), 202)


@router.delete("/backtests/{job_id}", status_code=204, responses={**DELETE_ERRORS, **_ACTIVE})
def delete_backtest(job_id: JobIdPath, store: Store) -> Response:
    try:
        return deleted(store.backtests.delete(job_id))
    except RunActive as exc:
        raise HTTPException(409, str(exc)) from None
