"""回測請求、結果與工作狀態的契約模型。

對應 contracts/strategy_spec.schema.json 與 contracts/api/{backtest_job,backtest_result}.schema.json。
參數間的大小關係（fast < slow、buy_below < sell_above）契約明定由伺服器檢查，不在此模型。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, model_validator

from kstock.userstate.contract import (
    ContractModel,
    DataVersion,
    DateTimeStr,
    IsoDate,
    JsonInt,
    SchemaVersion,
    Sha256Hex,
    Symbol,
    UuidStr,
)

Category = Literal["stock", "etf", "etn", "bond_etf"]
JobState = Literal["queued", "running", "done", "failed"]
Period = Annotated[JsonInt, Field(ge=1, le=500)]
Band = Annotated[float, Field(gt=0, lt=100)]
Count = Annotated[JsonInt, Field(ge=0)]
Ratio = Annotated[float, Field(ge=0, le=1)]


# ---------------------------------------------------------------- StrategySpec


class EmaCrossParams(ContractModel):
    fast: Period
    slow: Period


class MacdCrossParams(ContractModel):
    fast: Period
    slow: Period
    signal: Period
    rule: Literal["dif_above_signal", "dif_above_zero"]


class RsiBandParams(ContractModel):
    n: Period
    buy_below: Band
    sell_above: Band


class BreakoutParams(ContractModel):
    entry_n: Period
    exit_n: Period


TEMPLATE_PARAMS: dict[str, type[ContractModel]] = {
    "ema_cross": EmaCrossParams,
    "macd_cross": MacdCrossParams,
    "rsi_band": RsiBandParams,
    "breakout": BreakoutParams,
}


class CostSpec(ContractModel):
    schedule: Literal["cost_schedule.json@1"] = "cost_schedule.json@1"
    category_override: Category | None = None
    slippage_bps: Annotated[float, Field(ge=0, le=200)] = 0.0


class StrategySpec(ContractModel):
    """POST /api/v2/backtests 的請求本體；`model_dump()` 會補齊預設值。"""

    schema_version: SchemaVersion
    template: Literal["ema_cross", "macd_cross", "rsi_band", "breakout"]
    params: dict[str, Any]
    symbol: Symbol
    start: IsoDate
    end: IsoDate
    direction: Literal["long_only"] = "long_only"
    position_size: Literal["all_in"] = "all_in"
    cost: CostSpec = Field(default_factory=CostSpec)
    initial_capital_twd: Annotated[float, Field(gt=0)] = 1_000_000.0

    @model_validator(mode="after")
    def _params_match_template(self) -> StrategySpec:
        TEMPLATE_PARAMS[self.template].model_validate(self.params)
        return self

    @property
    def typed_params(self) -> ContractModel:
        """依 template 轉成對應的參數模型（整數欄位的 12.0 會正規化為 12）。"""
        return TEMPLATE_PARAMS[self.template].model_validate(self.params)


# ---------------------------------------------------------------- 回測結果


class ResultPeriod(ContractModel):
    start: IsoDate
    end: IsoDate
    bars: Count


class Conventions(ContractModel):
    execution: Literal["signal_t_close_effective_t1"]
    returns: Literal["backward_adjusted_total_return", "unadjusted_price_return"]
    benchmark: Literal["taiex_total_return", "equal_weight_fallback", "unavailable"]
    direction: Literal["long_only"]


class AppliedCost(ContractModel):
    effective_from: IsoDate
    effective_to: IsoDate | None
    commission_rate: float
    sell_tax_rate: float
    slippage_bps: float = None
    status: Literal["enacted", "pending_legislation"]


class PerformanceMetrics(ContractModel):
    total_return: float
    annual_return: float
    sharpe: float
    max_drawdown: Ratio
    volatility: Annotated[float, Field(ge=0)]
    trade_count: Count = None
    win_rate: Ratio | None = None
    exposure: Ratio | None = None


class ResultMetrics(ContractModel):
    """主結論以 net 與 excess_annual_return_net 為準；gross 只回答訊號有無 alpha。"""

    net: PerformanceMetrics
    gross: PerformanceMetrics
    buy_and_hold: PerformanceMetrics = None
    benchmark: PerformanceMetrics | None
    excess_annual_return_net: float | None = None


class EquityCurve(ContractModel):
    date: list[IsoDate]
    net: list[float]
    gross: list[float]
    buy_and_hold: list[float] = None
    benchmark: list[float | None]


class Trade(ContractModel):
    entry_date: IsoDate
    entry_price_raw: Annotated[float, Field(gt=0)]
    exit_date: IsoDate | None
    exit_price_raw: float | None
    holding_days: Count
    return_gross: float
    return_net: float
    status: Literal["closed", "open"]


class BacktestResult(ContractModel):
    schema_version: SchemaVersion
    data_version: DataVersion
    spec_hash: Sha256Hex
    symbol: Symbol
    category: Category
    period: ResultPeriod
    conventions: Conventions
    costs_applied: Annotated[list[AppliedCost], Field(min_length=1)]
    metrics: ResultMetrics
    equity: EquityCurve
    trades: list[Trade]
    limitations: Annotated[list[str], Field(min_length=1)]


# ---------------------------------------------------------------- 工作狀態


class JobError(ContractModel):
    model_config = ConfigDict(extra="allow")

    error_type: str
    message: str


class BacktestJob(ContractModel):
    """POST /api/v2/backtests（202）與 GET /api/v2/backtests/{job_id} 的回應。"""

    job_id: UuidStr
    state: JobState
    submitted_at: DateTimeStr = None
    started_at: DateTimeStr | None = None
    finished_at: DateTimeStr | None = None
    request_id: str = None
    spec: StrategySpec = None
    error: JobError | None = None
    result: BacktestResult | None = None

    @model_validator(mode="after")
    def _by_state(self) -> BacktestJob:
        if self.state == "done" and self.result is None:
            raise ValueError("state=done 必須附 result")
        if self.state == "failed" and self.error is None:
            raise ValueError("state=failed 必須附 error")
        return self
