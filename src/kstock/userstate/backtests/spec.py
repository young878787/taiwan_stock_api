"""回測與最佳化的請求模型（contracts/strategy_spec、optimize_spec）。

積木 id、參數範圍與成交時點的檢查依積木目錄，在 `kstock.backtest.blocks`；這裡只管格式。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, model_validator

from kstock.userstate.contract import ContractModel, IsoDate, JsonInt, SchemaVersion, _json_integer

Category = Literal["stock", "etf", "etn", "bond_etf"]
Execution = Literal["next_open", "next_close", "same_close"]
Timeframe = Literal["1d", "1w", "1mo"]
Objective = Literal["sharpe", "annual_return", "calmar", "sortino", "profit_factor"]
Scalar = int | float | str | bool
ParamValue = Scalar | list[str]

SpecVersion = Annotated[Literal[2], BeforeValidator(_json_integer)]
Lot = Annotated[Literal[1, 1000], BeforeValidator(_json_integer)]


class BlockCall(ContractModel):
    """用哪個積木、給什麼參數；省略的參數用目錄的預設值。"""

    block: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")]
    params: dict[str, ParamValue] = Field(default_factory=dict)


class SpecPeriod(ContractModel):
    start: IsoDate
    end: IsoDate


class PortfolioSpec(ContractModel):
    max_positions: Annotated[JsonInt, Field(ge=1, le=200)] = 1
    max_weight: Annotated[float, Field(gt=0, le=1)] | None = None
    reentry: Literal["after_reset", "immediate"] = "after_reset"


class ExecutionSpec(ContractModel):
    price: Execution = "next_open"
    lot: Lot = 1
    slippage_bps: Annotated[float, Field(ge=0, le=200)] = 0.0
    price_limits: bool = False


class CostSpecV2(ContractModel):
    schedule: Literal["cost_schedule.json@1"] = "cost_schedule.json@1"
    commission_discount: Annotated[float, Field(gt=0, le=1)] = 1.0
    min_commission_twd: Annotated[float, Field(ge=0, le=100)] = 20.0
    category_override: Category | None = None


class StrategySpec(ContractModel):
    """POST /api/v2/backtests 的請求本體；`model_dump()` 會補齊積木參數以外的預設值。"""

    schema_version: SpecVersion
    name: Annotated[str, Field(max_length=60)] = ""
    universe: BlockCall
    period: SpecPeriod
    timeframe: Timeframe = "1d"
    entry: BlockCall
    filters: Annotated[list[BlockCall], Field(max_length=8)] = Field(default_factory=list)
    ranking: BlockCall | None = None
    weight: BlockCall | None = None
    exits: Annotated[list[BlockCall], Field(max_length=12)] = Field(default_factory=list)
    portfolio: PortfolioSpec = Field(default_factory=PortfolioSpec)
    execution: ExecutionSpec = Field(default_factory=ExecutionSpec)
    cost: CostSpecV2 = Field(default_factory=CostSpecV2)
    capital_twd: Annotated[float, Field(ge=1000, le=1e12)] = 1_000_000.0


_PATH = r"^(entry|ranking|weight|universe|filters\.[0-7]|exits\.([0-9]|1[01])|portfolio)\.[a-z][a-z0-9_]{0,40}$"


SpecPath = Annotated[str, Field(pattern=_PATH)]


class SearchAxis(ContractModel):
    path: SpecPath
    values: Annotated[list[Scalar], Field(min_length=1, max_length=200)]
    also: Annotated[list[SpecPath], Field(max_length=8)] = Field(default_factory=list)


class OptimizeConstraints(ContractModel):
    min_trades: Annotated[JsonInt, Field(ge=0, le=100_000)] = 30
    max_drawdown: Annotated[float, Field(gt=0, le=1)] | None = None


class OptimizeValidation(ContractModel):
    holdout_years: Annotated[JsonInt, Field(ge=0, le=10)] = 2
    walk_forward: bool = True
    train_years: Annotated[JsonInt, Field(ge=1, le=15)] = 5
    test_years: Annotated[JsonInt, Field(ge=1, le=5)] = 1


class OptimizeSpec(ContractModel):
    """POST /api/v2/optimizations 的請求本體。"""

    schema_version: SchemaVersion
    base: StrategySpec
    space: Annotated[list[SearchAxis], Field(min_length=1, max_length=6)]
    ordered: Annotated[list[Annotated[list[SpecPath], Field(min_length=2, max_length=2)]], Field(max_length=16)] = Field(default_factory=list)
    method: Literal["grid", "random"] = "grid"
    max_trials: Annotated[JsonInt, Field(ge=2, le=5000)] = 1000
    seed: Annotated[JsonInt, Field(ge=0, le=2_147_483_647)] = 1
    objective: Objective = "sharpe"
    constraints: OptimizeConstraints = Field(default_factory=OptimizeConstraints)
    validation: OptimizeValidation = Field(default_factory=OptimizeValidation)

    @model_validator(mode="after")
    def _paths_are_unique(self) -> OptimizeSpec:
        paths = [path for axis in self.space for path in (axis.path, *axis.also)]
        if len(set(paths)) != len(paths):
            raise ValueError("space 的 path 與 also 不可重複")
        return self
