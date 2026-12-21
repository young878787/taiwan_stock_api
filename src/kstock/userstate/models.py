"""自選股、版面、線條的契約模型（contracts/api/{watchlist,layout}、contracts/drawing.schema.json）。

WP-D 直接拿來當請求本體。版面另依指標目錄檢查；讀取既有資料時以
`context={"skip_catalog": True}` 略過，避免目錄改版後舊版面讀不出來。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, ValidationInfo, model_validator

from kstock.userstate.catalog import check_indicator
from kstock.userstate.contract import (
    Color,
    ContractModel,
    DateTimeStr,
    IsoDate,
    SchemaVersion,
    Symbol,
    UuidStr,
)

Name = Annotated[str, Field(min_length=1, max_length=50)]


def _unique(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise ValueError("不得重複")
    return values


class Watchlist(ContractModel):
    id: UuidStr
    name: Name
    symbols: Annotated[list[Symbol], Field(max_length=500, json_schema_extra={"uniqueItems": True}), AfterValidator(_unique)]
    updated_at: DateTimeStr


class LayoutIndicator(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    params: dict[str, Any]
    visible: bool = True
    style: dict[str, Color] = None

    @model_validator(mode="after")
    def _in_catalog(self, info: ValidationInfo) -> LayoutIndicator:
        if not (info.context or {}).get("skip_catalog"):
            check_indicator(self.id, self.params)
        return self


class Layout(ContractModel):
    schema_version: SchemaVersion
    id: UuidStr
    name: Name
    interval: Literal["1d", "1w", "1mo"]
    adjust: Literal["none", "forward"]
    indicators: Annotated[list[LayoutIndicator], Field(max_length=20)]
    updated_at: DateTimeStr


class DrawingPoint(ContractModel):
    """錨點一律為原始價（未復權）＋交易日（D7）。"""

    time: IsoDate
    price_raw: Annotated[float, Field(gt=0)]


class DrawingStyle(ContractModel):
    color: Color = None
    width: Annotated[float, Field(ge=0.5, le=10)] = None
    dash: Literal["solid", "dashed", "dotted"] = None
    fill: Color = None


class DrawingParams(ContractModel):
    levels: Annotated[list[float], Field(min_length=1, max_length=20)] = None
    qty_lots: Annotated[float, Field(gt=0)] = None


DrawingTool = Literal[
    "trend_line",
    "horizontal_line",
    "ray",
    "parallel_channel",
    "fib_retracement",
    "rectangle",
    "text",
    "long_position",
    "short_position",
]

# 各工具需要的錨點數；部位規劃依序為進場、停利、停損。
_POINT_COUNT = {
    "horizontal_line": 1,
    "text": 1,
    "trend_line": 2,
    "ray": 2,
    "fib_retracement": 2,
    "rectangle": 2,
    "parallel_channel": 3,
    "long_position": 3,
    "short_position": 3,
}


class DrawingItem(ContractModel):
    id: UuidStr
    tool: DrawingTool
    points: Annotated[list[DrawingPoint], Field(min_length=1, max_length=3)]
    created_mode: Literal["raw", "forward"]
    style: DrawingStyle = None
    text: Annotated[str, Field(max_length=500)] = None
    locked: bool = False
    visible: bool = True
    params: DrawingParams = None
    created_at: DateTimeStr
    updated_at: DateTimeStr = None

    @model_validator(mode="after")
    def _by_tool(self) -> DrawingItem:
        expected = _POINT_COUNT[self.tool]
        if len(self.points) != expected:
            raise ValueError(f"{self.tool} 需要 {expected} 個錨點")
        if self.tool == "text" and self.text is None:
            raise ValueError("text 工具必須附 text")
        return self


class DrawingSet(ContractModel):
    """單一標的的線條集合。"""

    schema_version: SchemaVersion
    symbol: Symbol
    interval: Literal["1d"]
    updated_at: DateTimeStr = None
    items: Annotated[list[DrawingItem], Field(max_length=500)]
