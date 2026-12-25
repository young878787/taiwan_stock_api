"""指標目錄與後端計算。"""

from __future__ import annotations

import polars as pl
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError

from kstock import indicators
from kstock.server.data import between, dates, numbers
from kstock.server.models import IndicatorCatalog, IndicatorComputeRequest, IndicatorComputeResponse, IndicatorSpec
from kstock.server.responses import NOT_MODIFIED, cached, errors, uncached
from kstock.server.routers.common import AppSettings, check_range, load_bars, require
from kstock.storage.market_read import market_snapshot

router = APIRouter(prefix="/api/v2/indicators", tags=["indicators"])

# 單一標的日K的計算上限（台股約 250 根／年，足供 80 年）；超過代表資料異常
MAX_INPUT_BARS = 20_000
_PRICES = ("open", "high", "low", "close")


@router.get("", response_model=IndicatorCatalog, responses={**NOT_MODIFIED, **errors()})
def get_catalog(request: Request, settings: AppSettings) -> Response:
    """指標目錄（contracts/indicators.json 原樣）。"""
    return cached(request, (settings.contracts_dir / "indicators.json").read_bytes())


def _resolve(settings: AppSettings, position: int, spec: IndicatorSpec) -> dict:
    try:
        return indicators.validate_params(spec.id, spec.params, contracts_dir=settings.contracts_dir)
    except indicators.IndicatorParamError as exc:
        where = [] if exc.field == "id" else ["params"]
        where += [] if exc.field == "params" else [exc.field]
        loc = ("body", "indicators", position, *where)
        raise RequestValidationError([{"loc": loc, "msg": exc.reason, "type": "indicator_param"}]) from None


def _compute(settings: AppSettings, bars: pl.DataFrame, indicator_id: str, params: dict) -> pl.DataFrame:
    """缺價列與缺輸入值的列不參與計算，對應列填 null。"""
    spec = indicators.catalog(settings.contracts_dir)["indicators"]
    inputs = next(item["inputs"] for item in spec if item["id"] == indicator_id)
    used = {params["source"] if name == "source" else name for name in inputs} | set(_PRICES)
    rows = bars.with_row_index("row").filter(
        pl.all_horizontal(pl.col(name).cast(pl.Float64).is_finite().fill_null(False) for name in sorted(used))
    )
    result = indicators.compute(indicator_id, rows, params, contracts_dir=settings.contracts_dir)
    every = pl.DataFrame({"row": bars.with_row_index("row")["row"]})
    return every.join(result.with_columns(rows["row"]), on="row", how="left", maintain_order="left").drop("row")


@router.post("/compute", response_model=IndicatorComputeResponse, responses=errors(404, 413, 415, 422, 503))
def compute(request: Request, settings: AppSettings, body: IndicatorComputeRequest) -> Response:
    """以全部歷史計算後裁切到 start..end（裁切不影響暖機）。"""
    check_range(body.start, body.end)
    resolved = [_resolve(settings, position, spec) for position, spec in enumerate(body.indicators)]
    with market_snapshot(settings) as market:
        bars = load_bars(request, market, body.symbol, body.adjust)
    priced = bars.select(pl.all_horizontal(pl.col(_PRICES).is_not_null()).sum()).item()
    if priced > MAX_INPUT_BARS:
        raise HTTPException(422, f"輸入 {priced} 根超過上限 {MAX_INPUT_BARS}")
    days = between(bars.select("date").with_row_index("row"), body.start, body.end)
    results = []
    for spec, params in zip(body.indicators, resolved, strict=True):
        outputs = _compute(settings, bars, spec.id, params)[days["row"]]
        results.append(
            {"id": spec.id, "params": params, "outputs": {name: numbers(outputs[name]) for name in outputs.columns}}
        )
    return uncached(
        {
            "schema_version": 1,
            "symbol": body.symbol,
            "adjust": body.adjust,
            "data_version": require(market.data_version),
            "date": dates(days["date"]),
            "results": results,
        }
    )
