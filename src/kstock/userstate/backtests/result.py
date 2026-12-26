"""回測與最佳化的結果模型（contracts/api/backtest_result、backtest_trades、optimize_result）。

每個數字的定義寫在契約的 description；金額單位為元，一律已扣成本。
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from kstock.userstate.backtests.spec import Category, Execution, Objective, Scalar, SpecVersion, StrategySpec
from kstock.userstate.contract import (
    ContractModel,
    DataVersion,
    IsoDate,
    JsonInt,
    SchemaVersion,
    Sha256Hex,
    Symbol,
    UuidStr,
)

Count = Annotated[JsonInt, Field(ge=0)]
Ratio = Annotated[float, Field(ge=0, le=1)]
NonNegative = Annotated[float, Field(ge=0)]
ExitReason = Literal[
    "signal", "stop_loss", "take_profit", "trailing_stop", "max_hold", "rank_out", "delisted",
    "atr_stop", "breakeven", "profit_lock", "atr_trail", "stale_exit", "time_exit",
]
Limitations = Annotated[list[str], Field(min_length=1)]


class CurveMetrics(ContractModel):
    total_return: float
    annual_return: float
    sharpe: float | None
    sortino: float | None
    volatility: NonNegative
    max_drawdown: Ratio
    longest_drawdown_days: Count
    calmar: float | None


class NetMetrics(CurveMetrics):
    net_profit_twd: float
    exposure: Ratio
    max_position_weight: Ratio | None = None  # 2026-12 以前的結果沒有這一欄
    turnover_annual: NonNegative
    total_cost_twd: NonNegative
    commission_twd: NonNegative
    tax_twd: NonNegative
    slippage_twd: NonNegative


class ResultMetricsV2(ContractModel):
    net: NetMetrics
    benchmark: CurveMetrics | None
    buy_and_hold: CurveMetrics | None
    excess_annual_return: float | None


class ResultUniverse(ContractModel):
    label: str
    symbols: Count
    traded: Count


class ResultPeriodV2(ContractModel):
    start: IsoDate
    end: IsoDate
    bars: Count


class ConventionsV2(ContractModel):
    execution: Execution
    returns: Literal["backward_adjusted_total_return", "unadjusted_price_return"]
    benchmark: Literal["taiex_total_return", "unavailable"]
    direction: Literal["long_only"]
    price_limits: bool = False  # 2026-12 以前的結果沒有這一欄，一律沒有模擬


class AppliedCostV2(ContractModel):
    category: Category
    effective_from: IsoDate
    effective_to: IsoDate | None
    commission_rate: float
    sell_tax_rate: float
    slippage_bps: float
    min_commission_twd: float
    status: Literal["enacted", "pending_legislation"]


class OrderStats(ContractModel):
    closed_trades: Count
    open_positions: Count
    buy_orders: Count
    sell_orders: Count
    unfilled_cash: Count
    unfilled_lot: Count
    unfilled_limit_up: Count = 0
    delayed_limit_down: Count = 0
    win_rate: Ratio | None
    profit_factor: float | None
    avg_win_twd: float | None
    avg_loss_twd: float | None
    avg_return: float | None
    avg_holding_days: float | None


class ResultCurve(ContractModel):
    date: list[IsoDate]
    equity: list[float]
    benchmark: list[float | None]
    buy_and_hold: list[float] | None
    drawdown: list[float]


class YearRow(ContractModel):
    year: JsonInt
    partial: bool
    net_profit_twd: float
    net_return: float
    benchmark_return: float | None
    excess_return: float | None
    max_drawdown: Ratio
    closed_trades: Count


class MonthRow(ContractModel):
    year: JsonInt
    month: Annotated[JsonInt, Field(ge=1, le=12)]
    net_return: float
    benchmark_return: float | None


class SymbolRow(ContractModel):
    symbol: Symbol
    name: str
    category: Category
    closed_trades: Count
    open: bool
    net_profit_twd: float
    win_rate: Ratio | None


class ExitReasonRow(ContractModel):
    reason: ExitReason
    count: Count
    net_profit_twd: float


class AnomalyRow(ContractModel):
    symbol: Symbol
    date: IsoDate
    prev_date: IsoDate
    prev_close: float
    close: float
    adjusted_return: float
    reason: Literal["limit", "relisted"]
    held: bool


class BacktestResult(ContractModel):
    schema_version: SpecVersion
    data_version: DataVersion
    spec_hash: Sha256Hex
    universe: ResultUniverse
    period: ResultPeriodV2
    conventions: ConventionsV2
    costs_applied: list[AppliedCostV2]
    capital_twd: float
    metrics: ResultMetricsV2
    orders: OrderStats
    curve: ResultCurve
    yearly: list[YearRow]
    monthly: list[MonthRow]
    symbols: list[SymbolRow]
    exit_reasons: list[ExitReasonRow]
    anomalies: list[AnomalyRow]
    limitations: Limitations


# ---------------------------------------------------------------- 交易明細


class TradeRow(ContractModel):
    id: Count
    symbol: Symbol
    name: str
    status: Literal["closed", "open"]
    signal_date: IsoDate
    entry_date: IsoDate
    entry_price: float
    entry_shares: float
    entry_amount: float
    entry_cost: float
    exit_date: IsoDate | None
    exit_price: float | None
    exit_shares: float | None
    exit_amount: float | None
    exit_cost: float | None
    exit_reason: ExitReason | None
    last_price: float
    holding_days: Count
    net_profit_twd: float
    net_return: float


class BacktestTrades(ContractModel):
    job_id: UuidStr
    total: Count
    offset: Count
    limit: Annotated[JsonInt, Field(ge=1)]
    items: list[TradeRow]


# ---------------------------------------------------------------- 最佳化


class Span(ContractModel):
    start: IsoDate
    end: IsoDate


class TrialMetrics(ContractModel):
    total_return: float
    annual_return: float
    sharpe: float | None
    sortino: float | None
    calmar: float | None
    max_drawdown: Ratio
    profit_factor: float | None
    closed_trades: Count


class ResultAxis(ContractModel):
    path: str
    title: str
    unit: str | None
    values: list[Scalar]


class Trial(ContractModel):
    rank: Annotated[JsonInt, Field(ge=1)]
    params: dict[str, Scalar]
    objective: float | None
    eligible: bool
    metrics: TrialMetrics


class BestTrial(ContractModel):
    params: dict[str, Scalar]
    spec: StrategySpec
    in_sample: TrialMetrics
    holdout: TrialMetrics | None
    holdout_benchmark: float | None


class WalkForwardWindow(ContractModel):
    train: Span
    test: Span
    params: dict[str, Scalar] | None
    train_objective: float | None
    test_return: float
    test_benchmark_return: float | None
    test_closed_trades: Count


class WalkForwardCurve(ContractModel):
    date: list[IsoDate]
    equity: list[float]
    benchmark: list[float | None]


class WalkForward(ContractModel):
    windows: list[WalkForwardWindow]
    metrics: TrialMetrics
    benchmark_annual_return: float | None
    curve: WalkForwardCurve


class DeflatedSharpe(ContractModel):
    trials: Count
    observed: float
    expected_max: float
    probability: Ratio
    significant: bool


class Stability(ContractModel):
    best: float
    neighbor_median: float | None
    neighbors: Count
    warning: bool


class SearchPeriods(ContractModel):
    search: Span
    holdout: Span | None


class OptimizeResult(ContractModel):
    schema_version: SchemaVersion
    data_version: DataVersion
    spec_hash: Sha256Hex
    objective: Objective
    partial: bool
    planned: Count
    completed: Count
    invalid: Count
    periods: SearchPeriods
    axes: list[ResultAxis]
    trials: list[Trial]
    best: BestTrial | None
    walk_forward: WalkForward | None
    deflated_sharpe: DeflatedSharpe | None
    stability: Stability | None
    holdout_views: Count
    limitations: Limitations
