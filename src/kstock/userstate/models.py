"""自選股、版面、線條的契約模型（contracts/api/{watchlist,layout}、contracts/drawing.schema.json）。

WP-D 直接拿來當請求本體。版面另依指標目錄檢查；讀取既有資料時以
`context={"skip_catalog": True}` 略過，避免目錄改版後舊版面讀不出來。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BeforeValidator, Field, ValidationInfo, model_validator

from kstock.userstate.catalog import check_indicator
from kstock.userstate.contract import (
    Color,
    ContractModel,
    DateTimeStr,
    IsoDate,
    JsonInt,
    SchemaVersion,
    Symbol,
    UuidStr,
    _json_integer,
)

Name = Annotated[str, Field(min_length=1, max_length=50)]


def _unique(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise ValueError("不得重複")
    return values


WatchlistSymbols = Annotated[
    list[Symbol], Field(max_length=500, json_schema_extra={"uniqueItems": True}), AfterValidator(_unique)
]


class WatchlistSection(ContractModel):
    id: UuidStr
    name: Name
    collapsed: bool = False
    symbols: WatchlistSymbols


class Watchlist(ContractModel):
    """`symbols` 是成員與順序的唯一依據；`sections` 只分組，與它不一致時由讀取端忽略多出的代碼（見契約）。"""

    id: UuidStr
    name: Name
    symbols: WatchlistSymbols
    sections: Annotated[list[WatchlistSection], Field(max_length=50)] = None
    updated_at: DateTimeStr


class PaneState(ContractModel):
    height: Annotated[JsonInt, Field(ge=60, le=600)] = None
    collapsed: bool = False


class LineStyle(ContractModel):
    width: Annotated[JsonInt, Field(ge=1, le=4)] = None
    dash: Literal["solid", "dashed", "dotted"] = None


class LayoutIndicator(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    params: dict[str, Any]
    visible: bool = True
    style: dict[str, Color] = None
    color_index: Annotated[int, Field(ge=0, le=19)] = None
    line: dict[str, LineStyle] = None
    pane: PaneState = None

    @model_validator(mode="after")
    def _in_catalog(self, info: ValidationInfo) -> LayoutIndicator:
        if not (info.context or {}).get("skip_catalog"):
            check_indicator(self.id, self.params)
        return self


CHIPS_SERIES = {
    "institutional": ("total", "foreign", "investment_trust", "dealer"),
    "margin": ("margin_balance", "short_balance", "short_ratio"),
}


class LayoutChips(ContractModel):
    kind: Literal["institutional", "margin"]
    series: Literal["total", "foreign", "investment_trust", "dealer", "margin_balance", "short_balance", "short_ratio"]
    visible: bool = True
    pane: PaneState = None

    @model_validator(mode="after")
    def _series_of_kind(self) -> LayoutChips:
        if self.series not in CHIPS_SERIES[self.kind]:
            raise ValueError(f"{self.kind} 沒有序列 {self.series}")
        return self


class LayoutMarks(ContractModel):
    ex_dividend: bool = True


class LayoutCompare(ContractModel):
    symbol: Symbol
    color: Color
    visible: bool = True


class Layout(ContractModel):
    schema_version: SchemaVersion
    id: UuidStr
    name: Name
    interval: Literal["15m", "1h", "4h", "1d", "1w", "1mo"]
    adjust: Literal["none", "forward"]
    chart_type: Literal["candle", "hollow", "ohlc", "area"] = "candle"
    price_scale: Literal["linear", "log", "percent"] = "linear"
    invert_scale: bool = False
    indicators: Annotated[list[LayoutIndicator], Field(max_length=20)]
    chips: Annotated[list[LayoutChips], Field(max_length=2)] = None
    marks: LayoutMarks = None
    compare: Annotated[list[LayoutCompare], Field(max_length=3)] = None
    updated_at: DateTimeStr

    @model_validator(mode="after")
    def _no_duplicates(self, info: ValidationInfo) -> Layout:
        if (info.context or {}).get("skip_catalog"):
            return self
        for name, keys in (
            ("chips", [c.kind for c in self.chips or []]),
            ("compare", [c.symbol for c in self.compare or []]),
        ):
            if len(set(keys)) != len(keys):
                raise ValueError(f"{name} 不可重複")
        return self


MAX_DRAWINGS = 500
MAX_POINTS = 500
MAX_OPS = 200


class DrawingPoint(ContractModel):
    """錨點一律為原始價（未復權）＋交易日（D7）；`offset` 是相對當日 K 棒中心的位移（根）；
    `clock` 是在分K 上畫時的 K 棒時刻，日K 忽略。"""

    time: IsoDate
    price_raw: Annotated[float, Field(gt=0)]
    offset: Annotated[float, Field(ge=-0.5, le=0.5)] = None
    clock: Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")] = None


class DrawingStyle(ContractModel):
    color: Color = None
    width: Annotated[float, Field(ge=0.5, le=40)] = None
    dash: Literal["solid", "dashed", "dotted"] = None
    fill: Color = None
    font_size: Annotated[float, Field(ge=8, le=72)] = None


class DrawingParams(ContractModel):
    levels: Annotated[list[float], Field(min_length=1, max_length=20)] = None
    qty_lots: Annotated[float, Field(gt=0)] = None
    extend_left: bool = False
    extend_right: bool = False
    middle_line: bool = True


# 各工具的錨點數（下限, 上限）；部位規劃依序為進場、停利、停損。
_POINT_RANGE = {
    "trend_line": (2, 2),
    "ray": (2, 2),
    "horizontal_line": (1, 1),
    "horizontal_ray": (1, 1),
    "vertical_line": (1, 1),
    "cross_line": (1, 1),
    "arrow": (2, 2),
    "parallel_channel": (3, 3),
    "rectangle": (2, 2),
    "ellipse": (2, 2),
    "triangle": (3, 3),
    "polyline": (2, MAX_POINTS),
    "brush": (2, MAX_POINTS),
    "highlighter": (2, MAX_POINTS),
    "fib_retracement": (2, 2),
    "fib_extension": (3, 3),
    "fib_channel": (3, 3),
    "long_position": (3, 3),
    "short_position": (3, 3),
    "text": (1, 1),
    "callout": (2, 2),
    "price_label": (1, 1),
    "measure": (2, 2),
    "limit_price": (1, 1),
}
DrawingTool = Literal[tuple(_POINT_RANGE)]
_NEEDS_TEXT = {"text", "callout"}


class DrawingItem(ContractModel):
    id: UuidStr
    tool: DrawingTool
    points: Annotated[list[DrawingPoint], Field(min_length=1, max_length=MAX_POINTS)]
    created_mode: Literal["raw", "forward"]
    style: DrawingStyle = None
    text: Annotated[str, Field(max_length=500)] = None
    locked: bool = False
    visible: bool = True
    z: Annotated[JsonInt, Field(ge=-1_000_000, le=1_000_000)] = 0
    params: DrawingParams = None
    created_at: DateTimeStr
    updated_at: DateTimeStr = None

    @model_validator(mode="after")
    def _by_tool(self) -> DrawingItem:
        low, high = _POINT_RANGE[self.tool]
        if not low <= len(self.points) <= high:
            raise ValueError(f"{self.tool} 需要 {low if low == high else f'{low}～{high}'} 個錨點")
        if self.tool in _NEEDS_TEXT and self.text is None:
            raise ValueError(f"{self.tool} 工具必須附 text")
        return self


Revision = Annotated[JsonInt, Field(ge=0)]


class DrawingSet(ContractModel):
    """單一標的的線條；有 `since_rev` 時是增量，否則是全量。"""

    schema_version: Annotated[Literal[2], BeforeValidator(_json_integer)]
    symbol: Symbol
    interval: Literal["1d"]
    updated_at: DateTimeStr = None
    rev: Revision = None
    since_rev: Revision = None
    deleted: list[UuidStr] = None
    items: Annotated[list[DrawingItem], Field(max_length=MAX_DRAWINGS)]


class DrawingOp(ContractModel):
    op_id: UuidStr
    type: Literal["put", "delete"]
    item: DrawingItem = None
    id: UuidStr = None
    base_rev: Revision

    @model_validator(mode="after")
    def _by_type(self) -> DrawingOp:
        if (self.type == "put") != (self.item is not None) or (self.type == "delete") != (self.id is not None):
            raise ValueError("put 只帶 item、delete 只帶 id")
        return self

    @property
    def target_id(self) -> str:
        return self.item.id if self.item is not None else self.id


class DrawingOpsRequest(ContractModel):
    client_id: UuidStr
    ops: Annotated[list[DrawingOp], Field(min_length=1, max_length=MAX_OPS)]


class DrawingOpResult(ContractModel):
    op_id: UuidStr
    id: UuidStr
    status: Literal["applied", "duplicate", "conflict"]
    rev: Revision
    item: DrawingItem = None


class DrawingOpsResponse(ContractModel):
    symbol: Symbol
    rev: Revision
    results: list[DrawingOpResult]


class DrawingEvent(ContractModel):
    """SSE `drawings` 事件的 data：只通知哪一檔到第幾版。"""

    symbol: Symbol
    rev: Revision
    client_id: str | None


PreferenceKey = Literal[
    "drawing_defaults",
    "first_run",
    "indicator_favorites",
    "indicator_templates",
    "recent_symbols",
    "theme",
    "watchlist_view",
]


class Preference(ContractModel):
    """一項偏好；沒存過時 `value` 與 `updated_at` 都是 None。"""

    key: PreferenceKey
    value: Any
    updated_at: DateTimeStr | None


class PreferenceRequest(ContractModel):
    value: dict[str, Any] | list[Any] | str | float | JsonInt | bool
