"""回測工作的回應模型（contracts/api/backtest_job、backtest_list、backtest_update）。"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from kstock.userstate.backtests.result import BacktestResultV2, Count, OptimizeResult, Ratio, Span
from kstock.userstate.backtests.spec import OptimizeSpec, StrategySpecV2
from kstock.userstate.contract import ContractModel, DataVersion, DateTimeStr, JsonInt, UuidStr

JobKind = Literal["backtest", "optimization"]
JobStateV2 = Literal["queued", "running", "done", "failed", "cancelled"]


class JobErrorV2(ContractModel):
    error_type: str
    message: str


class JobProgress(ContractModel):
    done: Count
    total: Count
    label: str


class BacktestJobV2(ContractModel):
    job_id: UuidStr
    kind: JobKind
    state: JobStateV2
    name: str
    legacy: bool
    pinned: bool
    submitted_at: DateTimeStr
    started_at: DateTimeStr | None
    finished_at: DateTimeStr | None
    request_id: str | None
    data_version: DataVersion | None
    queue_position: Count | None
    progress: JobProgress | None
    spec: StrategySpecV2 | OptimizeSpec
    error: JobErrorV2 | None
    result: BacktestResultV2 | OptimizeResult | None

    @model_validator(mode="after")
    def _by_state(self) -> BacktestJobV2:
        if self.state == "done" and not self.legacy and self.result is None:
            raise ValueError("state=done 必須附 result")
        if self.state == "failed" and self.error is None:
            raise ValueError("state=failed 必須附 error")
        return self


class RunSummary(ContractModel):
    net_profit_twd: float | None
    total_return: float | None
    annual_return: float | None
    sharpe: float | None
    max_drawdown: Ratio | None
    closed_trades: Count | None
    trials: Count | None


class BacktestListItem(ContractModel):
    job_id: UuidStr
    kind: JobKind
    state: JobStateV2
    name: str
    label: str
    legacy: bool
    pinned: bool
    submitted_at: DateTimeStr
    finished_at: DateTimeStr | None
    data_version: DataVersion | None
    progress: JobProgress | None
    error: JobErrorV2 | None
    period: Span
    summary: RunSummary | None


class BacktestList(ContractModel):
    total: Count
    next_offset: Annotated[JsonInt, Field(ge=0)] | None
    items: list[BacktestListItem]


class BacktestUpdate(ContractModel):
    """PATCH 的本體：改名稱或釘選，至少給一項。"""

    name: Annotated[str, Field(max_length=60)] = None
    pinned: bool = None

    @model_validator(mode="after")
    def _not_empty(self) -> BacktestUpdate:
        if not self.model_fields_set:
            raise ValueError("至少要給 name 或 pinned")
        return self
