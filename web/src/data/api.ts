/** API v2 型別化用戶端（設計文件 §6.1 全部端點）。 */
import { createHttp, type HttpOptions, type Query } from "./http";
import type { AuthUser, LoginRequest, PasswordRequest, Preference, PreferenceRequest } from "./types/account";
import type { BacktestJobV2, BacktestList, BacktestTrades, BacktestUpdate, StrategySpecV2 } from "./types/backtest";
import type {
  BarsResponse,
  ChipsResponse,
  IndicatorCatalog,
  IndicatorComputeRequest,
  IndicatorComputeResponse,
  IntradayBarsResponse,
  JobState,
  LiveFocusRequest,
  LiveQuotesResponse,
  QuotesResponse,
  SymbolListResponse,
  SymbolMeta,
} from "./types/market";
import type { MarketCapResponse, ResearchReport, ResearchReportsResponse } from "./types/research";
import type { OptimizeSpec, StrategyCatalog } from "./types/strategy";
import type { AlertsResponse, JobRunsResponse, LogsResponse, SystemStatus } from "./types/system";
import type { DrawingOpsRequest, DrawingOpsResponse, DrawingSet, Layout, LayoutListResponse, Watchlist, WatchlistListResponse } from "./types/user";

/** 條件請求的結果：304 → notModified。 */
export type Revalidated<T> = { notModified: true } | { notModified: false; data: T; etag: string | null };

export interface BarsQuery extends Query {
  start?: string;
  end?: string;
  adjust?: "none" | "forward";
}

export interface DateRange extends Query {
  start?: string;
  end?: string;
}

export interface JobsQuery extends Query {
  since?: string;
  state?: JobState;
  job?: string;
}

export interface LogsQuery extends Query {
  run_id?: string;
  job?: string;
  category?: LogsResponse["events"][number]["category"];
  level?: LogsResponse["events"][number]["level"];
  since?: string;
  limit?: number;
}

const CHUNK_URL = /^\/serve\/bars\/daily\/[0-9A-Z]+\.(tail|hist)\.[0-9a-f]{8,64}\.kbr$/;

export function createApiClient(options: HttpOptions = {}) {
  const send = createHttp(options);
  const id = encodeURIComponent;
  const json = <T>(response: Response) => response.json() as Promise<T>;
  const binary = (response: Response) => response.arrayBuffer();
  const nothing = async () => {};

  const get = <T>(path: string, query?: Query, signal?: AbortSignal) => send(path, { ...(query && { query }), signal }, json<T>);
  const remove = (path: string, signal?: AbortSignal) => send(path, { method: "DELETE", signal }, nothing);
  const put = (path: string, body: unknown, signal?: AbortSignal) => send(path, { method: "PUT", body, signal }, nothing);
  const post = <T>(path: string, body: unknown, signal?: AbortSignal) => send(path, { method: "POST", body, signal }, json<T>);
  const revalidate = <T>(path: string, etag?: string | null, signal?: AbortSignal) =>
    send(path, { etag: etag ?? null, signal }, async (response): Promise<Revalidated<T>> => {
      if (response.status === 304) return { notModified: true };
      return { notModified: false, data: await json<T>(response), etag: response.headers.get("ETag") };
    });

  const barsPath = (symbol: string) => `/api/v2/bars/${id(symbol)}`;
  const barsQuery = ({ start, end, adjust }: BarsQuery, format: "json" | "kbr"): Query => ({
    interval: "1d",
    start,
    end,
    adjust,
    format,
  });
  const WATCHLISTS = "/api/v2/user/watchlists";
  const LAYOUTS = "/api/v2/user/layouts";
  const BACKTESTS = "/api/v2/backtests";
  const runPath = (jobId: string) => `${BACKTESTS}/${id(jobId)}`;
  const preferencePath = (key: Preference["key"]) => `/api/v2/user/preferences/${key}`;
  const drawingsPath = (symbol: string) => `/api/v2/user/drawings/${id(symbol)}`;

  return {
    /** 目前登入的人；沒登入時 401。 */
    getMe: (signal?: AbortSignal) => get<AuthUser>("/api/v2/auth/me", undefined, signal),
    login: (request: LoginRequest) => post<AuthUser>("/api/v2/auth/login", request),
    logout: () => send("/api/v2/auth/logout", { method: "POST", body: {} }, nothing),
    changePassword: (request: PasswordRequest) => post<AuthUser>("/api/v2/auth/password", request),
    getPreference: (key: Preference["key"], signal?: AbortSignal) => get<Preference>(preferencePath(key), undefined, signal),
    putPreference: (key: Preference["key"], value: PreferenceRequest["value"]) => put(preferencePath(key), { value }),

    getSymbols: ({ etag, signal }: { etag?: string | null; signal?: AbortSignal } = {}) =>
      revalidate<SymbolListResponse>("/api/v2/symbols", etag, signal),
    getSymbolMeta: (symbol: string, { etag, signal }: { etag?: string | null; signal?: AbortSignal } = {}) =>
      revalidate<SymbolMeta>(`/api/v2/symbols/${id(symbol)}/meta`, etag, signal),
    /** meta.chunks[].url 指向的 KBR1 靜態分塊。 */
    getChunk: async (url: string, signal?: AbortSignal): Promise<ArrayBuffer> => {
      if (!CHUNK_URL.test(url)) throw new Error(`不是合法的分塊 URL：${url}`);
      return send(url, { signal }, binary);
    },
    getBars: (symbol: string, query: BarsQuery = {}, signal?: AbortSignal) =>
      get<BarsResponse>(barsPath(symbol), barsQuery(query, "json"), signal),
    getBarsKbr: (symbol: string, query: BarsQuery = {}, signal?: AbortSignal) =>
      send(barsPath(symbol), { query: barsQuery(query, "kbr"), signal }, binary),
    /** 15 分K；1 小時、4 小時由圖表合成。 */
    getIntradayBars: (symbol: string, signal?: AbortSignal) => get<IntradayBarsResponse>(`${barsPath(symbol)}/intraday`, undefined, signal),
    /** 盤中行情與連線狀態，一次最多 500 檔；沒有行情的代碼略過。 */
    getLiveQuotes: (symbols: readonly string[], signal?: AbortSignal) =>
      get<LiveQuotesResponse>("/api/v2/live/quotes", { symbols: symbols.join(",") }, signal),
    /** 回報正在看的標的，回傳那一檔的行情。 */
    postLiveFocus: (focus: LiveFocusRequest, signal?: AbortSignal) => post<LiveQuotesResponse>("/api/v2/live/focus", focus, signal),
    getChips: <K extends ChipsResponse["kind"]>(symbol: string, kind: K, range: DateRange = {}, signal?: AbortSignal) =>
      get<Extract<ChipsResponse, { kind: K }>>(`/api/v2/chips/${id(symbol)}`, { kind, ...range }, signal),
    /** 多檔最後交易日行情，一次最多 500 檔。 */
    getQuotes: (symbols: readonly string[], signal?: AbortSignal) =>
      get<QuotesResponse>("/api/v2/quotes", { symbols: symbols.join(",") }, signal),
    /** date 不給時為最新快照。 */
    getMarketCap: (query: { date?: string; limit?: number } = {}, signal?: AbortSignal) =>
      get<MarketCapResponse>("/api/v2/universe/market-cap", query, signal),

    getIndicatorCatalog: (signal?: AbortSignal) => get<IndicatorCatalog>("/api/v2/indicators", undefined, signal),
    computeIndicators: (request: IndicatorComputeRequest, signal?: AbortSignal) =>
      post<IndicatorComputeResponse>("/api/v2/indicators/compute", request, signal),

    /** 策略積木目錄：表單依它產生。 */
    getStrategies: (signal?: AbortSignal) => get<StrategyCatalog>("/api/v2/strategies", undefined, signal),
    submitBacktest: (spec: StrategySpecV2, signal?: AbortSignal) => post<BacktestJobV2>(BACKTESTS, spec, signal),
    /** 之後的查詢、取消、刪除與回測共用。 */
    submitOptimization: (spec: OptimizeSpec, signal?: AbortSignal) => post<BacktestJobV2>("/api/v2/optimizations", spec, signal),
    listBacktests: (query: { offset?: number; limit?: number } = {}, signal?: AbortSignal) => get<BacktestList>(BACKTESTS, query, signal),
    getBacktest: (jobId: string, signal?: AbortSignal) => get<BacktestJobV2>(runPath(jobId), undefined, signal),
    /** 一次最多 5,000 筆。 */
    getBacktestTrades: (jobId: string, query: { symbol?: string; offset?: number; limit?: number } = {}, signal?: AbortSignal) =>
      get<BacktestTrades>(`${runPath(jobId)}/trades`, query, signal),
    updateBacktest: (jobId: string, change: BacktestUpdate) =>
      send(runPath(jobId), { method: "PATCH", body: change }, json<BacktestJobV2>),
    cancelBacktest: (jobId: string) => post<BacktestJobV2>(`${runPath(jobId)}/cancel`, {}),
    deleteBacktest: (jobId: string) => remove(runPath(jobId)),
    listResearchReports: (signal?: AbortSignal) => get<ResearchReportsResponse>("/api/v2/research/reports", undefined, signal),
    getResearchReport: (name: string, signal?: AbortSignal) =>
      get<ResearchReport>(`/api/v2/research/reports/${id(name)}`, undefined, signal),
    getResearchTradesCsv: (name: string, file: string, signal?: AbortSignal) =>
      send(`/api/v2/research/reports/${id(name)}/trades/${id(file)}`, { signal }, (response) => response.text()),

    listWatchlists: async (signal?: AbortSignal) =>
      (await get<WatchlistListResponse>(WATCHLISTS, undefined, signal)).watchlists,
    getWatchlist: (watchlistId: string, signal?: AbortSignal) =>
      get<Watchlist>(`${WATCHLISTS}/${id(watchlistId)}`, undefined, signal),
    putWatchlist: (watchlist: Watchlist, signal?: AbortSignal) => put(`${WATCHLISTS}/${id(watchlist.id)}`, watchlist, signal),
    deleteWatchlist: (watchlistId: string, signal?: AbortSignal) => remove(`${WATCHLISTS}/${id(watchlistId)}`, signal),
    listLayouts: async (signal?: AbortSignal) => (await get<LayoutListResponse>(LAYOUTS, undefined, signal)).layouts,
    getLayout: (layoutId: string, signal?: AbortSignal) => get<Layout>(`${LAYOUTS}/${id(layoutId)}`, undefined, signal),
    putLayout: (layout: Layout, signal?: AbortSignal) => put(`${LAYOUTS}/${id(layout.id)}`, layout, signal),
    deleteLayout: (layoutId: string, signal?: AbortSignal) => remove(`${LAYOUTS}/${id(layoutId)}`, signal),
    /** 帶 sinceRev 取增量；回應沒有 since_rev 時是全量。 */
    getDrawings: (symbol: string, sinceRev?: number, signal?: AbortSignal) =>
      get<DrawingSet>(drawingsPath(symbol), { since_rev: sinceRev }, signal),
    /** 逐條寫入；op_id 相同不會重複套用，可放心重送。 */
    postDrawingOps: (symbol: string, request: DrawingOpsRequest, signal?: AbortSignal) =>
      send(`${drawingsPath(symbol)}/ops`, { method: "POST", body: request, keepalive: true, signal }, json<DrawingOpsResponse>),

    getSystemStatus: (signal?: AbortSignal) => get<SystemStatus>("/api/v2/system/status", undefined, signal),
    getSystemJobs: (query: JobsQuery = {}, signal?: AbortSignal) => get<JobRunsResponse>("/api/v2/system/jobs", query, signal),
    getSystemAlerts: (query: { open?: boolean } = {}, signal?: AbortSignal) =>
      get<AlertsResponse>("/api/v2/system/alerts", query, signal),
    getSystemLogs: (query: LogsQuery = {}, signal?: AbortSignal) => get<LogsResponse>("/api/v2/system/logs", query, signal),
    getMetrics: (signal?: AbortSignal) => send("/metrics", { signal }, (response) => response.text()),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;
