"""跨標的查詢：多檔 × 日期區間，或單日全市場；可排序、篩選、分頁，也可下載 CSV。"""

from __future__ import annotations

import base64
import json
import re
import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Annotated, Any, Literal

import polars as pl
from fastapi import APIRouter, HTTPException, Query, Request, Response

from kstock.db import DatabaseBusy
from kstock.server.auth.router import CurrentUser
from kstock.server.data import BAR_COLUMNS, chip_columns, dates, numbers, shares
from kstock.server.models import ChipsKind, MarketScope, QueryBarsResponse, QueryChipsResponse
from kstock.server.responses import NOT_MODIFIED, cached, dumps, errors
from kstock.server.routers.common import AppSettings, DateQuery, check_range, require
from kstock.storage.market_read import OPERATORS, Condition, PageQuery, market_snapshot

router = APIRouter(prefix="/api/v2/query", tags=["query"])

MAX_ROWS = 5_000
MAX_CONCURRENT = 2
_MAX_SYMBOLS = 500  # 同自選清單上限
_MAX_FILTERS = 8
_CSV = "text/csv; charset=utf-8"
_CODE = re.compile(r"[0-9A-Z]{1,16}")
_NUMBER = r"-?[0-9]{1,18}(?:\.[0-9]{1,6})?"

SymbolsQuery = Annotated[
    str | None,
    Query(
        pattern=rf"^[0-9]{{4}}[0-9A-Z]{{0,2}}(,[0-9]{{4}}[0-9A-Z]{{0,2}}){{0,{_MAX_SYMBOLS - 1}}}$",
        description=f"逗號分隔的代碼，最多 {_MAX_SYMBOLS} 檔；省略＝全市場，此時 start 與 end 必須是同一天",
    ),
]
SortQuery = Annotated[
    str, Query(pattern=r"^-?[a-z_]{1,32}$", description="排序欄位，前面加 - 為由大到小；空值一律排最後")
]
FilterQuery = Annotated[
    list[Annotated[str, Query(pattern=rf"^[a-z_]{{1,32}}:(?:{'|'.join(OPERATORS)}):{_NUMBER}$")]],
    Query(max_length=_MAX_FILTERS, description="欄位:比較:數值，例 volume_shares:gte:1000000；可重複，全部都要符合"),
]
CursorQuery = Annotated[str | None, Query(max_length=512, description="上一頁的 next_cursor；其他參數要相同")]
LimitQuery = Annotated[int, Query(ge=1, le=MAX_ROWS)]
FormatQuery = Annotated[
    Literal["json", "csv"], Query(description="csv 的分頁規則相同，下一頁的游標在 X-Next-Cursor 標頭")
]
_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {"schema": {"type": "string"}}}},
    **NOT_MODIFIED,
    **errors(422, 429, 503),
}


class QuerySlots:
    """每位使用者同時最多幾個查詢：不讓一個人的大查詢占滿連線池。"""

    def __init__(self, limit: int = MAX_CONCURRENT) -> None:
        self._limit = limit
        self._running: Counter[str] = Counter()
        self._lock = threading.Lock()

    @contextmanager
    def take(self, user_id: str) -> Iterator[None]:
        with self._lock:
            if self._running[user_id] >= self._limit:
                raise HTTPException(429, f"同時最多 {self._limit} 個查詢，請等前一個完成", {"Retry-After": "1"})
            self._running[user_id] += 1
        try:
            yield
        finally:
            with self._lock:
                self._running[user_id] -= 1
                if not self._running[user_id]:
                    del self._running[user_id]


def _encode_cursor(sort: str, row: dict[str, Any]) -> str:
    value = row[sort.removeprefix("-")]
    if isinstance(value, date):
        value = value.isoformat()
    text = json.dumps([sort, value, row["symbol"], row["date"].isoformat()], separators=(",", ":"))
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str, sort: str) -> tuple[Any, str, date]:
    try:
        text = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        given, value, symbol, day = json.loads(text)
        column = sort.removeprefix("-")
        if given != sort or not _CODE.fullmatch(symbol):
            raise ValueError
        if column == "date":
            value = date.fromisoformat(value)
        elif column in ("symbol", "market"):
            if value is not None and not _CODE.fullmatch(value):
                raise ValueError
        elif value is not None:
            float(value)  # 只收數字，且要在資料庫的範圍內
            if isinstance(value, str | bool):
                raise ValueError
        return value, symbol, date.fromisoformat(day)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise HTTPException(422, "cursor 無效：要用上一頁回傳的值，且排序不能改") from None


def _conditions(filters: list[str], allowed: tuple[str, ...]) -> list[Condition]:
    found = []
    for text in filters:
        column, operator, value = text.split(":")
        if column not in allowed:
            raise HTTPException(422, f"不能篩選 {column}；可用欄位：{'、'.join(allowed)}")
        found.append(Condition(column, operator, float(value)))
    return found


def _page_query(
    table: str, columns: tuple[str, ...], symbols: str | None, start: str | None, end: str | None,
    sort: str, filters: list[str], cursor: str | None, limit: int, market: str | None = None,
) -> PageQuery:
    check_range(start, end)
    if symbols is None and (start is None or start != end):
        raise HTTPException(422, "沒有指定 symbols 時只能查一天：start 與 end 要是同一天")
    column = sort.removeprefix("-")
    if column not in columns:
        raise HTTPException(422, f"不能依 {column} 排序；可用欄位：{'、'.join(columns)}")
    texts = ("symbol", "market", "date")
    return PageQuery(
        table=table,
        columns=columns,
        sort=column,
        descending=sort.startswith("-"),
        limit=limit + 1,  # 多一列就知道有沒有下一頁
        symbols=None if symbols is None else list(dict.fromkeys(symbols.split(","))),
        start=date.fromisoformat(start) if start else None,
        end=date.fromisoformat(end) if end else None,
        market=market,
        conditions=_conditions(filters, tuple(c for c in columns if c not in texts)),
        after=None if cursor is None else _decode_cursor(cursor, sort),
    )


def _run(request: Request, settings: AppSettings, user: CurrentUser, query: PageQuery, sort: str):
    """回傳（這一頁, 下一頁的游標, 資料版本）。"""
    slots: QuerySlots = request.app.state.query_slots
    try:
        with slots.take(user.id), market_snapshot(settings) as market:
            version, frame = require(market.data_version), market.page(query)
    except DatabaseBusy:
        raise HTTPException(503, "查詢超過時限，請縮小日期區間或減少標的") from None
    limit = query.limit - 1
    more = _encode_cursor(sort, frame.row(limit - 1, named=True)) if frame.height > limit else None
    return frame.head(limit), more, version


def _csv(request: Request, frame: pl.DataFrame, cursor: str | None, name: str) -> Response:
    response = cached(request, frame.write_csv().encode(), _CSV)
    response.headers["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    if cursor is not None:
        response.headers["X-Next-Cursor"] = cursor
    return response


@router.get("/bars", response_model=QueryBarsResponse, responses=_RESPONSES)
def query_bars(
    request: Request,
    settings: AppSettings,
    user: CurrentUser,
    symbols: SymbolsQuery = None,
    start: DateQuery = None,
    end: DateQuery = None,
    market: MarketScope = "all",
    sort: SortQuery = "symbol",
    filter: FilterQuery = [],  # noqa: B006  （FastAPI 每次請求都會複製預設值）
    cursor: CursorQuery = None,
    limit: LimitQuery = 1_000,
    format: FormatQuery = "json",
) -> Response:
    """日K（原始價，未復權）。"""
    columns = ("symbol", "market", *BAR_COLUMNS)
    scope = None if market == "all" else market
    query = _page_query("daily", columns, symbols, start, end, sort, filter, cursor, limit, scope)
    frame, more, version = _run(request, settings, user, query, sort)
    if format == "csv":
        return _csv(request, frame, more, "bars")
    document = {
        "schema_version": 1,
        "data_version": version,
        "columns": {
            "symbol": frame["symbol"].to_list(),
            "market": frame["market"].to_list(),
            "date": dates(frame["date"]),
            **{name: numbers(frame[name]) for name in BAR_COLUMNS[1:]},
        },
        "next_cursor": more,
    }
    return cached(request, dumps(document))


@router.get("/chips", response_model=QueryChipsResponse, responses=_RESPONSES)
def query_chips(
    request: Request,
    settings: AppSettings,
    user: CurrentUser,
    kind: ChipsKind,
    symbols: SymbolsQuery = None,
    start: DateQuery = None,
    end: DateQuery = None,
    sort: SortQuery = "symbol",
    filter: FilterQuery = [],  # noqa: B006
    cursor: CursorQuery = None,
    limit: LimitQuery = 1_000,
    format: FormatQuery = "json",
) -> Response:
    """三大法人或融資融券，單位股。"""
    values = tuple(c for c in chip_columns(kind) if c != "date")
    query = _page_query(kind, ("symbol", "date", *values), symbols, start, end, sort, filter, cursor, limit)
    frame, more, version = _run(request, settings, user, query, sort)
    if format == "csv":
        whole = pl.DataFrame({name: shares(frame[name]) for name in values}, schema=dict.fromkeys(values, pl.Int64))
        return _csv(request, pl.concat([frame.select("symbol", "date"), whole], how="horizontal"), more, kind)
    document = {
        "schema_version": 1,
        "kind": kind,
        "data_version": version,
        "columns": {
            "symbol": frame["symbol"].to_list(),
            "date": dates(frame["date"]),
            **{name: shares(frame[name]) for name in values},
        },
        "next_cursor": more,
    }
    return cached(request, dumps(document))
