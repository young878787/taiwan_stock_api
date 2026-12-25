"""API v2 的回應／請求模型：供 OpenAPI 產生，規格以 `contracts/api/` 的手寫 Schema 為準。

兩者一致性由 `tests/server/test_server_openapi.py` 以 `contracts/examples/` 雙向驗證。
自選股、版面、線條直接用 `kstock.userstate` 的契約模型。
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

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
from kstock.userstate.models import Layout, Watchlist

Adjust = Literal["none", "forward"]
ChipsKind = Literal["institutional", "margin"]
Market = Literal["TSE", "OTC", "EMG"]
MarketScope = Literal["all", "TSE", "OTC"]
Category = Literal["stock", "etf", "etn", "bond_etf"]
Light = Literal["green", "yellow", "red"]
JobState = Literal["scheduled", "running", "success", "skipped_holiday", "retry_wait", "failed", "quarantined"]
ErrorType = Literal[
    "network",
    "rate_limited",
    "upstream_not_ready",
    "holiday",
    "upstream_schema_changed",
    "quality_gate",
    "data_conflict",
    "bug",
]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogCategory = Literal["scheduler", "ingest", "quality", "serving", "api", "backtest", "shioaji", "audit", "alert"]

TaipeiDateTime = Annotated[DateTimeStr, Field(pattern=r"\+08:00$")]
JobName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
RuleName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
FileName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+$")]
CsvName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+\.csv$")]
NumberColumn = list[float | None]
ShareColumn = list[JsonInt | None]


class ErrorBody(ContractModel):
    detail: str | list[Any]
    request_id: str = None


# ── 登入 ──

Username = Annotated[str, Field(min_length=1, max_length=32)]
Password = Annotated[str, Field(min_length=1, max_length=128)]


class LoginRequest(ContractModel):
    username: Username
    password: Password


class PasswordRequest(ContractModel):
    current_password: Password
    new_password: Annotated[str, Field(min_length=8, max_length=128)]


class AuthUser(ContractModel):
    user_id: UuidStr
    username: Username
    role: Literal["admin", "member"]


# ── 行情 ──


class SymbolListing(ContractModel):
    symbol: Symbol
    name: str
    market: Market
    category: Category
    industry: str | None
    list_date: IsoDate | None
    delist_date: IsoDate | None
    status: Literal["active", "delisted", "suspended"]


class SymbolListResponse(ContractModel):
    schema_version: SchemaVersion
    data_version: DataVersion
    symbols: list[SymbolListing]


class ChunkInfo(ContractModel):
    part: Literal["tail", "hist"]
    url: Annotated[str, Field(pattern=r"^/serve/bars/daily/[0-9A-Z]+\.(tail|hist)\.[0-9a-f]{8,64}\.kbr$")]
    rows: Annotated[JsonInt, Field(ge=0)]
    first_date: IsoDate | None
    last_date: IsoDate | None
    sha256: Sha256Hex
    bytes: Annotated[JsonInt, Field(ge=16)]


class AdjustEvent(ContractModel):
    ex_date: IsoDate
    prev_close: Annotated[float, Field(gt=0)]
    ref_price: Annotated[float, Field(gt=0)]
    kind: Literal["cash_dividend", "stock_dividend", "cash_and_stock", "capital_reduction", "split", "other"]


class SymbolMeta(ContractModel):
    schema_version: SchemaVersion
    symbol: Symbol
    name: str
    market: Market
    category: Category
    industry: str | None = None
    list_date: IsoDate | None = None
    delist_date: IsoDate | None = None
    tick_rule: Literal["stock", "etf"]
    last_date: IsoDate | None
    provisional_volume_date: IsoDate | None
    data_version: DataVersion
    chunks: Annotated[list[ChunkInfo], Field(max_length=2)]
    adjust_events: list[AdjustEvent]


Price = Annotated[float, Field(gt=0)]


class QuoteItem(ContractModel):
    symbol: Symbol
    date: IsoDate
    close: Price | None
    base: Price | None
    change: float | None
    change_pct: float | None
    volume_shares: Annotated[JsonInt, Field(ge=0)] | None
    avg_volume_30d_shares: Annotated[float, Field(ge=0)] | None
    ex_dividend: bool
    provisional: bool


class QuotesResponse(ContractModel):
    schema_version: SchemaVersion
    data_version: DataVersion
    quotes: Annotated[list[QuoteItem], Field(max_length=500)]
    missing: Annotated[list[Symbol], Field(max_length=500)]


# ── 研究宇宙 ──


class MarketCapItem(ContractModel):
    rank: Annotated[JsonInt, Field(ge=1)]
    symbol: Symbol
    name: str
    market: Literal["TSE", "OTC"]
    industry: str | None
    close: Annotated[float, Field(gt=0)]
    price_date: IsoDate
    shares_issued: Annotated[JsonInt, Field(ge=1)]
    market_cap_twd: Annotated[float, Field(gt=0)]


class MarketCapResponse(ContractModel):
    schema_version: SchemaVersion
    data_version: DataVersion
    requested_date: IsoDate | None
    as_of: IsoDate
    market: MarketScope
    eligible_count: Annotated[JsonInt, Field(ge=0)]
    items: Annotated[list[MarketCapItem], Field(max_length=500)]


class BarsColumns(ContractModel):
    date: list[IsoDate]
    open: NumberColumn
    high: NumberColumn
    low: NumberColumn
    close: NumberColumn
    volume_shares: NumberColumn
    turnover_twd: NumberColumn


class BarsResponse(ContractModel):
    schema_version: SchemaVersion
    symbol: Symbol
    interval: Literal["1d"]
    adjust: Adjust
    data_version: DataVersion
    columns: BarsColumns


# ── 盤中（分K 與即時行情） ──

BarTime = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d$")]
ShareCount = Annotated[JsonInt, Field(ge=0)]


class IntradayColumns(ContractModel):
    time: list[BarTime]
    open: list[Price]
    high: list[Price]
    low: list[Price]
    close: list[Price]
    volume_shares: list[ShareCount]
    complete: list[bool]


class IntradayBarsResponse(ContractModel):
    schema_version: SchemaVersion
    symbol: Symbol
    interval: Literal["15m"]
    data_version: DataVersion
    live_date: IsoDate | None
    columns: IntradayColumns


class LiveStatus(ContractModel):
    state: Literal["off", "closed", "live", "delayed", "down"]
    reason: Literal["failures", "daily_limit", "stale", "starting"] | None
    as_of: TaipeiDateTime | None
    delay_s: ShareCount | None


class LiveBar(ContractModel):
    time: BarTime
    open: Price
    high: Price
    low: Price
    close: Price
    volume_shares: ShareCount
    complete: bool


class LiveQuote(ContractModel):
    symbol: Symbol
    date: IsoDate
    time: TaipeiDateTime
    open: Price | None
    high: Price | None
    low: Price | None
    close: Price | None
    base: Price | None
    prev_close: Price | None
    volume_shares: ShareCount
    bar: LiveBar | None


class LiveQuotesResponse(ContractModel):
    schema_version: SchemaVersion
    status: LiveStatus
    quotes: Annotated[list[LiveQuote], Field(max_length=100)]


class LiveFocusRequest(ContractModel):
    client_id: UuidStr
    symbol: Symbol


class InstitutionalColumns(ContractModel):
    date: list[IsoDate]
    foreign_buy: ShareColumn
    foreign_sell: ShareColumn
    investment_trust_buy: ShareColumn
    investment_trust_sell: ShareColumn
    dealer_buy: ShareColumn
    dealer_sell: ShareColumn


class MarginColumns(ContractModel):
    date: list[IsoDate]
    margin_balance: ShareColumn
    margin_buy: ShareColumn
    margin_sell: ShareColumn
    short_balance: ShareColumn
    short_sell: ShareColumn
    short_cover: ShareColumn


class InstitutionalChips(ContractModel):
    schema_version: SchemaVersion
    symbol: Symbol
    kind: Literal["institutional"]
    data_version: DataVersion
    columns: InstitutionalColumns


class MarginChips(ContractModel):
    schema_version: SchemaVersion
    symbol: Symbol
    kind: Literal["margin"]
    data_version: DataVersion
    columns: MarginColumns


ChipsResponse = Annotated[InstitutionalChips | MarginChips, Field(discriminator="kind")]


# ── 跨標的查詢 ──

NextCursor = Annotated[str, Field(min_length=1)] | None


class QueryBarsColumns(BarsColumns):
    symbol: list[Symbol]
    market: list[Market | None]


class QueryBarsResponse(ContractModel):
    schema_version: SchemaVersion
    data_version: DataVersion
    columns: QueryBarsColumns
    next_cursor: NextCursor


class QueryInstitutionalColumns(InstitutionalColumns):
    symbol: list[Symbol]


class QueryMarginColumns(MarginColumns):
    symbol: list[Symbol]


class QueryInstitutional(ContractModel):
    schema_version: SchemaVersion
    kind: Literal["institutional"]
    data_version: DataVersion
    columns: QueryInstitutionalColumns
    next_cursor: NextCursor


class QueryMargin(ContractModel):
    schema_version: SchemaVersion
    kind: Literal["margin"]
    data_version: DataVersion
    columns: QueryMarginColumns
    next_cursor: NextCursor


QueryChipsResponse = Annotated[QueryInstitutional | QueryMargin, Field(discriminator="kind")]


# ── 指標 ──


class IndicatorTolerance(ContractModel):
    abs_or_rel: Annotated[float, Field(gt=0)]
    rule: str


class IndicatorParam(ContractModel):
    name: str
    type: Literal["integer", "number", "enum"]
    default: int | float | str
    min: float = None
    max: float = None
    values: list[str] = None
    label: str = None


class IndicatorOutput(ContractModel):
    name: str
    label: str = None


class IndicatorDefinition(ContractModel):
    id: str
    name: str
    short_name: str = None
    category: Literal["trend", "momentum", "volatility", "volume"] = None
    summary: str = None
    keywords: list[str] = None
    pane: Literal["main", "sub", "volume"]
    inputs: list[Literal["source", "open", "high", "low", "close", "volume_shares"]]
    params: list[IndicatorParam]
    constraints: list[str] = None
    outputs: list[IndicatorOutput]
    warmup: dict[str, str]
    formula: str


class IndicatorCatalog(ContractModel):
    schema_version: SchemaVersion
    tolerance: IndicatorTolerance
    conventions: list[str]
    indicators: list[IndicatorDefinition]


class IndicatorSpec(ContractModel):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    params: dict[str, Any]


class IndicatorComputeRequest(ContractModel):
    symbol: Symbol
    start: IsoDate = None
    end: IsoDate = None
    adjust: Adjust = "none"
    indicators: Annotated[list[IndicatorSpec], Field(min_length=1, max_length=20)]


class IndicatorResult(ContractModel):
    id: str
    params: dict[str, Any]
    outputs: dict[str, NumberColumn]


class IndicatorComputeResponse(ContractModel):
    schema_version: SchemaVersion
    symbol: Symbol
    adjust: Adjust
    data_version: DataVersion
    date: list[IsoDate]
    results: list[IndicatorResult]


# ── 研究報告 ──


class ResearchReportSummary(ContractModel):
    name: FileName
    title: str
    kind: Literal["factor_report", "backtest_report", "exec_timing_report", "oos_report", "other"]
    updated_at: DateTimeStr
    trades: list[str] = None


class ResearchReportsResponse(ContractModel):
    reports: list[ResearchReportSummary]


class ResearchReport(ContractModel):
    name: FileName
    markdown: str
    trades: list[CsvName]


# ── 回測 ──


class StrategyTemplate(ContractModel):
    id: Literal["ema_cross", "macd_cross", "rsi_band", "breakout"]
    title: str
    description: str
    params_schema: dict[str, Any]


class StrategiesResponse(ContractModel):
    schema_version: SchemaVersion
    templates: list[StrategyTemplate]


# ── 使用者資料清單 ──


class WatchlistListResponse(ContractModel):
    watchlists: list[Watchlist]


class LayoutListResponse(ContractModel):
    layouts: list[Layout]


# ── 系統 ──


class TableStatus(ContractModel):
    table: str
    last_date: IsoDate | None
    lag_trading_days: Annotated[JsonInt, Field(ge=0)] | None
    light: Light


class JobSummary(ContractModel):
    job: str
    last_state: JobState | None
    last_run_id: str | None
    last_success_at: DateTimeStr | None
    last_failure_at: DateTimeStr | None


class HealthReason(ContractModel):
    rule: RuleName
    light: Literal["yellow", "red"]
    detail: str


class SystemStatus(ContractModel):
    generated_at: TaipeiDateTime
    overall: Light
    heartbeat_age_s: Annotated[float, Field(ge=0)] | None
    data_version: DataVersion | None
    tables: list[TableStatus]
    jobs: list[JobSummary]
    reasons: list[HealthReason]
    disk_free_gb: float | None
    open_alerts: Annotated[JsonInt, Field(ge=0)]


class JobRun(ContractModel):
    run_id: Annotated[str, Field(min_length=8)]
    job: str
    trade_date: IsoDate | None
    state: JobState
    attempt: Annotated[JsonInt, Field(ge=1)]
    started_at: DateTimeStr | None
    finished_at: DateTimeStr | None
    error_type: ErrorType | None
    rows: JsonInt | None = None
    message: str | None = None
    trigger: Literal["schedule", "catch_up", "chained", "manual"] = None


class JobRunsResponse(ContractModel):
    runs: list[JobRun]


class Alert(ContractModel):
    id: JsonInt
    rule: RuleName
    key: str
    light: Literal["yellow", "red"]
    state: Literal["open", "resolved"]
    first_at: TaipeiDateTime
    last_at: TaipeiDateTime
    resolved_at: DateTimeStr | None
    message: str
    run_id: str | None = None


class AlertsResponse(ContractModel):
    alerts: list[Alert]


class LogEvent(ContractModel):
    """contracts/log_event.schema.json。"""

    schema_version: SchemaVersion = 1
    ts: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?\+08:00$")]
    level: LogLevel
    category: LogCategory
    logger: Annotated[
        str,
        Field(pattern=r"^kstock\.(scheduler|ingest|quality|serving|api|backtest|shioaji|audit|alert)(\.[a-z0-9_]+)*$"),
    ]
    event: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    msg: str
    run_id: str | None = None
    job: JobName | None = None
    request_id: str | None = None
    symbol: str | None = None
    trade_date: IsoDate | None = None
    source: Literal["twse", "tpex", "finmind", "shioaji", "yfinance", "mis", "fugle", "internal"] | None = None
    rows: Annotated[JsonInt, Field(ge=0)] | None = None
    duration_ms: Annotated[float, Field(ge=0)] | None = None
    error_type: ErrorType | None = None
    exc: str | None = None
    payload_path: str | None = None
    extra: dict[str, Any] = None

    @model_validator(mode="after")
    def _error_has_type(self) -> LogEvent:
        if self.level in ("ERROR", "CRITICAL") and self.error_type is None:
            raise ValueError("ERROR 以上必須有 error_type")
        return self


class LogsResponse(ContractModel):
    events: list[LogEvent]
    truncated: bool
