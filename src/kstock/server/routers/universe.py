"""研究宇宙：市值排名。"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response

from kstock.server.data import dates, numbers
from kstock.server.models import MarketCapResponse, MarketScope
from kstock.server.responses import NOT_MODIFIED, Payload, dumps, errors, payload, respond
from kstock.server.routers.common import AppSettings, Cache, DateQuery, require
from kstock.storage.market_read import market_release
from kstock.storage.parquet import ParquetStore
from kstock.universe.market_cap import NoUsableSnapshot, rank_market_cap

router = APIRouter(prefix="/api/v2/universe", tags=["universe"])


@router.get("/market-cap", response_model=MarketCapResponse,
            responses={**NOT_MODIFIED, **errors(404, 422, 503)})
def get_market_cap(
    request: Request,
    settings: AppSettings,
    cache: Cache,
    on: Annotated[DateQuery, Query(alias="date")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    market: MarketScope = "all",
) -> Response:
    """市值前 N 名普通股：`date`（含）以前最近的快照，收盤（原始價）× 同日發行股數。"""
    store = ParquetStore(settings_=settings)

    def build() -> tuple[str, Payload]:
        # 排名讀快取檔。寫入時資料庫先換版、檔案後換：算完資料庫仍是同一版，檔案途中就沒換過；否則這次不快取
        version = require(store.data_version())
        ready = payload(dumps(_document(store, on, limit, market, version)))
        return version if market_release(settings) == version else "", ready

    return respond(request, cache.get("market", require(market_release(settings)), ("market_cap", on, limit, market), build))


def _document(store: ParquetStore, on: str | None, limit: int, market: str, version: str) -> dict:
    as_of = date.fromisoformat(on) if on else None
    try:
        ranking = rank_market_cap(store, as_of, limit=limit, market=market)
    except NoUsableSnapshot as exc:
        first = exc.first_available
        if as_of is not None and first is not None and as_of < first:
            raise HTTPException(404, f"{on} 早於第一個可用的市值快照 {first.isoformat()}") from None
        raise HTTPException(503, str(exc)) from None

    items = ranking.items
    columns = {name: items[name].to_list() for name in ("rank", "symbol", "name", "market", "industry",
                                                        "shares_issued")}
    columns |= {"close": numbers(items["close"]), "price_date": dates(items["price_date"]),
                "market_cap_twd": numbers(items["market_cap_twd"])}
    return {
        "schema_version": 1,
        "data_version": version,
        "requested_date": on,
        "as_of": ranking.as_of.isoformat(),
        "market": market,
        "eligible_count": ranking.eligible_count,
        "items": [{name: columns[name][i] for name in items.columns} for i in range(items.height)],
    }
