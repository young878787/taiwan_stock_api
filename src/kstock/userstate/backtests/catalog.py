"""策略積木目錄的模型（contracts/strategy_blocks）。內容由 `python -m kstock.backtest.blocks` 產生。"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from kstock.userstate.backtests.spec import Execution
from kstock.userstate.contract import ContractModel, SchemaVersion

Available = Literal["prior", "close", "evening"]
BlockKind = Literal["universe", "entry", "filter", "ranking", "weight", "exit"]


class Choice(ContractModel):
    value: str
    title: str


class BlockParam(ContractModel):
    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")]
    title: str
    type: Literal["int", "float", "choice", "symbols"]
    default: int | float | str | list[str] | None
    min: float | None
    max: float | None
    step: float | None
    unit: str | None
    choices: list[Choice] | None
    description: str


class CatalogField(ContractModel):
    id: str
    title: str
    available: Available
    available_text: str
    source: str


class CatalogExecution(ContractModel):
    id: Execution
    title: str
    accepts: list[Available]


class StrategyBlock(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")]
    kind: BlockKind
    title: str
    description: str
    fields: list[str]
    available: Available
    params: list[BlockParam]
    ordered: list[Annotated[list[str], Field(min_length=2, max_length=2)]]


class CatalogMetric(ContractModel):
    id: str
    title: str
    definition: str


class StrategyCatalog(ContractModel):
    schema_version: SchemaVersion
    fields: list[CatalogField]
    executions: list[CatalogExecution]
    blocks: Annotated[list[StrategyBlock], Field(min_length=1)]
    metrics: list[CatalogMetric]
