// 由 web/scripts/gen-types.mjs 從 contracts/openapi.v2.json 產生，勿手改；重產：pnpm -C web gen:types
// tsc 型別檢查即測試：任一行不成立，代表 API 實作與手寫 Schema 的型別分歧。
import type {
  AuthUser,
  LoginRequest,
  PasswordRequest,
  Preference,
  PreferenceRequest,
} from "./account";
import type {
  BarsResponse,
  ChipsResponse,
  ErrorBody,
  Indicator,
  IndicatorCatalog,
  IndicatorComputeRequest,
  IndicatorComputeResponse,
  IntradayBarsResponse,
  LiveFocusRequest,
  LiveQuotesResponse,
  Param,
  QueryBarsResponse,
  QueryChipsResponse,
  QuotesResponse,
  SymbolListResponse,
  SymbolMeta,
} from "./market";
import type {
  BacktestJob,
  BacktestResult,
  MarketCapResponse,
  ResearchReport,
  ResearchReportsResponse,
  StrategiesResponse,
  StrategySpec,
} from "./research";
import type {
  AlertsResponse,
  JobRunsResponse,
  LogEvent,
  LogsResponse,
  SystemStatus,
} from "./system";
import type {
  DrawingItem,
  DrawingOp,
  DrawingOpResult,
  DrawingOpsRequest,
  DrawingOpsResponse,
  DrawingPoint,
  DrawingSet,
  DrawingStyle,
  Layout,
  LayoutListResponse,
  Watchlist,
  WatchlistListResponse,
} from "./user";
import type { components } from "./openapi";

type Api = components["schemas"];
/** 連同所有巢狀欄位改為必填：抓出「一邊少了選填欄位」這種單靠可指派性看不出的差異。 */
type Deep<T> = T extends object ? { [K in keyof T]-?: Deep<T[K]> } : T;
type Mutual<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Same<A, B> = Mutual<A, B> extends true ? Mutual<Deep<A>, Deep<B>> : false;
type Assert<T extends true> = T;

export type OpenapiCompat = [
  Assert<Same<AlertsResponse, Api["AlertsResponse"]>>,
  Assert<Same<AuthUser, Api["AuthUser"]>>,
  Assert<Same<Omit<BacktestJob, "spec">, Omit<Api["BacktestJob"], "spec">>>,
  Assert<Same<BacktestResult, Api["BacktestResult"]>>,
  Assert<Same<BarsResponse, Api["BarsResponse"]>>,
  Assert<Same<ChipsResponse, Api["InstitutionalChips"] | Api["MarginChips"]>>,
  Assert<Same<DrawingItem, Api["DrawingItem"]>>,
  Assert<Same<DrawingOp, Api["DrawingOp"]>>,
  Assert<Same<DrawingOpResult, Api["DrawingOpResult"]>>,
  Assert<Same<DrawingOpsRequest, Api["DrawingOpsRequest"]>>,
  Assert<Same<DrawingOpsResponse, Api["DrawingOpsResponse"]>>,
  Assert<Same<DrawingPoint, Api["DrawingPoint"]>>,
  Assert<Same<DrawingSet, Api["DrawingSet"]>>,
  Assert<Same<DrawingStyle, Api["DrawingStyle"]>>,
  Assert<Same<ErrorBody, Api["ErrorBody"]>>,
  Assert<Same<Indicator, Api["IndicatorDefinition"]>>,
  Assert<Same<IndicatorCatalog, Api["IndicatorCatalog"]>>,
  Assert<Same<IndicatorComputeRequest, Api["IndicatorComputeRequest"]>>,
  Assert<Same<IndicatorComputeResponse, Api["IndicatorComputeResponse"]>>,
  Assert<Same<IntradayBarsResponse, Api["IntradayBarsResponse"]>>,
  Assert<Same<JobRunsResponse, Api["JobRunsResponse"]>>,
  Assert<Same<Layout, Api["Layout"]>>,
  Assert<Same<LayoutListResponse, Api["LayoutListResponse"]>>,
  Assert<Same<LiveFocusRequest, Api["LiveFocusRequest"]>>,
  Assert<Same<LiveQuotesResponse, Api["LiveQuotesResponse"]>>,
  Assert<Same<LogEvent, Api["LogEvent"]>>,
  Assert<Same<LoginRequest, Api["LoginRequest"]>>,
  Assert<Same<LogsResponse, Api["LogsResponse"]>>,
  Assert<Same<MarketCapResponse, Api["MarketCapResponse"]>>,
  Assert<Same<Param, Api["IndicatorParam"]>>,
  Assert<Same<PasswordRequest, Api["PasswordRequest"]>>,
  Assert<Same<Preference, Api["Preference"]>>,
  Assert<Same<PreferenceRequest, Api["PreferenceRequest"]>>,
  Assert<Same<QueryBarsResponse, Api["QueryBarsResponse"]>>,
  Assert<Same<QueryChipsResponse, Api["QueryInstitutional"] | Api["QueryMargin"]>>,
  Assert<Same<QuotesResponse, Api["QuotesResponse"]>>,
  Assert<Same<ResearchReport, Api["ResearchReport"]>>,
  Assert<Same<ResearchReportsResponse, Api["ResearchReportsResponse"]>>,
  Assert<Same<StrategiesResponse, Api["StrategiesResponse"]>>,
  Assert<Same<Omit<StrategySpec, "params">, Omit<Api["StrategySpec"], "params">>>,
  Assert<Same<SymbolListResponse, Api["SymbolListResponse"]>>,
  Assert<Same<SymbolMeta, Api["SymbolMeta"]>>,
  Assert<Same<SystemStatus, Api["SystemStatus"]>>,
  Assert<Same<Watchlist, Api["Watchlist"]>>,
  Assert<Same<WatchlistListResponse, Api["WatchlistListResponse"]>>,
];
