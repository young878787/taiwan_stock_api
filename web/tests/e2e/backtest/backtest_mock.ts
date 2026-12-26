/** 回測頁的假 API：積木目錄用正式那份，結果由合成行情產生（兩檔、跨年、有持倉中的部位）。 */
import { readFileSync } from "node:fs";

import type { Page } from "@playwright/test";

import type { BacktestJob, BacktestList, BacktestResult, BacktestTrades, OptimizeResult, OptimizeSpec, StrategyCatalog, StrategySpec } from "../../../src/data";
import { synthetic, type Dataset } from "../chart_mock";

export type Job = BacktestJob;
type Trade = BacktestTrades["items"][number];

const CONTRACTS = new URL("../../../../contracts/", import.meta.url);
export const contract = <T>(path: string): T => JSON.parse(readFileSync(new URL(path, CONTRACTS), "utf-8")) as T;
export const CATALOG = contract<StrategyCatalog>("strategy_blocks.json");

export const DATA: Dataset[] = [synthetic("2330", 900, 250), synthetic("2317", 900, 250)];
const BARS = [...(DATA[0] as Dataset).hist, ...(DATA[0] as Dataset).tail];
export const PERIOD = BARS.slice(100, 700);
export const day = (i: number): string => PERIOD.at(i)?.date as string;
export const JOB_ID = "44444444-4444-4444-8444-444444444444";
const CAPITAL = 1_000_000;

function trade(id: number, symbol: string, name: string, from: number, to: number | null, extra: Partial<Trade> = {}): Trade {
  const entry = PERIOD[from]?.close as number;
  const last = PERIOD.at(to ?? -1)?.close as number;
  const profit = (last - entry) * 1000 - 500;
  return {
    id,
    symbol,
    name,
    status: to === null ? "open" : "closed",
    signal_date: day(from - 1),
    entry_date: day(from),
    entry_price: entry,
    entry_shares: 1000,
    entry_amount: entry * 1000,
    entry_cost: 142,
    exit_date: to === null ? null : day(to),
    exit_price: to === null ? null : last,
    exit_shares: to === null ? null : 1000,
    exit_amount: to === null ? null : last * 1000,
    exit_cost: to === null ? null : 358,
    exit_reason: to === null ? null : "signal",
    last_price: last,
    holding_days: (to ?? PERIOD.length - 1) - from,
    net_profit_twd: profit,
    net_return: profit / (entry * 1000),
    ...extra,
  };
}

export const TRADES: Trade[] = [
  trade(1, "2330", "台積電", 20, 60),
  trade(2, "2317", "鴻海", 80, 120, { exit_reason: "stop_loss", net_profit_twd: -10_500, net_return: -0.105 }),
  trade(3, "2330", "台積電", 200, 260, { net_profit_twd: 25_000, net_return: 0.25 }),
  trade(4, "2330", "台積電", 550, null, { net_profit_twd: 1_200, net_return: 0.012 }),
];

export interface Variant {
  benchmark?: boolean;
  /** false＝正本沒有任何復權事件資料。 */
  adjusted?: boolean;
}

export function result({ benchmark = true, adjusted = true }: Variant = {}): BacktestResult {
  const base = contract<BacktestResult>("examples/api/backtest_result/valid_open_position.json");
  const first = PERIOD[0]?.close as number;
  const curve = (scale: number) => PERIOD.map((b) => Math.round(CAPITAL * (1 + (b.close / first - 1) * scale)));
  const equity = curve(0.8);
  let peak = CAPITAL;
  const drawdown = equity.map((v) => v / (peak = Math.max(peak, v)) - 1);
  const months = [...new Set(PERIOD.map((b) => b.date.slice(0, 7)))].map((m, i) => ({
    year: Number(m.slice(0, 4)),
    month: Number(m.slice(5)),
    net_return: ((i % 7) - 3) * 0.031,
    benchmark_return: benchmark ? 0.01 : null,
  }));
  const years = [...new Set(months.map((m) => m.year))];
  const compared = <T>(value: T): T | null => (benchmark ? value : null);
  return {
    ...base,
    universe: { label: "市值前 100 名", symbols: 137, traded: 2 },
    period: { start: day(0), end: day(-1), bars: PERIOD.length },
    conventions: {
      ...base.conventions,
      price_limits: false,
      returns: adjusted ? "backward_adjusted_total_return" : "unadjusted_price_return",
      benchmark: benchmark ? "taiex_total_return" : "unavailable",
    },
    metrics: {
      ...base.metrics,
      net: { ...base.metrics.net, net_profit_twd: 123_400, total_return: 0.1234, annual_return: 0.0321 },
      benchmark: compared({ ...(base.metrics.benchmark as object), total_return: 0.0801, annual_return: 0.0105 } as never),
      excess_annual_return: compared(0.0216),
    },
    orders: { ...base.orders, closed_trades: 3, open_positions: 1, buy_orders: 4, sell_orders: 3, unfilled_cash: 12, unfilled_lot: 7, win_rate: 2 / 3, profit_factor: 1.8, avg_holding_days: 46.7 },
    curve: { date: PERIOD.map((b) => b.date), equity, benchmark: benchmark ? curve(0.5) : PERIOD.map(() => null), buy_and_hold: curve(1.6), drawdown },
    yearly: years.map((year, i) => ({
      year,
      partial: i === 0 || i === years.length - 1,
      net_profit_twd: (i - 1) * 60_000,
      net_return: (i - 1) * 0.06,
      benchmark_return: compared(0.05),
      excess_return: compared((i - 1) * 0.06 - 0.05),
      max_drawdown: 0.08,
      closed_trades: i + 1,
    })),
    monthly: months,
    symbols: [
      { symbol: "2330", name: "台積電", category: "stock", closed_trades: 2, open: true, net_profit_twd: 133_900, win_rate: 1 },
      { symbol: "2317", name: "鴻海", category: "stock", closed_trades: 1, open: false, net_profit_twd: -10_500, win_rate: 0 },
    ],
    exit_reasons: [
      { reason: "signal", count: 2, net_profit_twd: 45_000 },
      { reason: "stop_loss", count: 1, net_profit_twd: -10_500 },
    ],
    anomalies: [{ symbol: "2317", date: day(90), prev_date: day(89), prev_close: 100, close: 150, adjusted_return: 0.5, reason: "limit", held: true }],
    limitations: ["策略觸發就成交：未考慮漲跌停與單量能否成交。", ...(benchmark ? [] : ["TAIEX 報酬指數（含息）未涵蓋整段期間，基準從缺。"])],
  };
}

/** 快線 4 個值 × 慢線 3 個值；最佳點四周也好，樣本外比樣本內差。 */
export function optimized(extra: Partial<OptimizeResult> = {}): OptimizeResult {
  const base = contract<OptimizeResult>("examples/api/optimize_result/valid_grid.json");
  const [fast, slow] = [[5, 10, 15, 20], [40, 60, 80]];
  const metrics = (sharpe: number) => ({ ...(base.trials[0] as OptimizeResult["trials"][number]).metrics, sharpe, annual_return: sharpe / 10 });
  const trials = fast
    .flatMap((f) => slow.map((s) => ({ params: { "entry.fast": f, "entry.slow": s }, objective: Number((1.2 - Math.abs(f - 10) / 8 - Math.abs(s - 60) / 40).toFixed(2)) })))
    .sort((a, b) => b.objective - a.objective)
    .map((t, i) => ({ ...t, rank: i + 1, eligible: i < 10, metrics: metrics(t.objective) }));
  const dates = PERIOD.slice(300, 500).map((b) => b.date);
  const best = base.best as NonNullable<OptimizeResult["best"]>;
  const walk = base.walk_forward as NonNullable<OptimizeResult["walk_forward"]>;
  return {
    ...base,
    planned: 12,
    completed: 12,
    axes: base.axes.map((axis, i) => ({ ...axis, title: `進場「EMA 交叉」：${i === 0 ? "快線根數" : "慢線根數"}`, values: i === 0 ? fast : slow })),
    trials,
    best: { ...best, params: { "entry.fast": 10, "entry.slow": 60 }, in_sample: metrics(1.2), holdout: metrics(0.4) },
    walk_forward: { ...walk, curve: { date: dates, equity: dates.map((_, i) => 1 + i / 1000), benchmark: dates.map((_, i) => 1 + i / 800) } },
    holdout_views: 2,
    ...extra,
  };
}

export const job = (state: Job["state"], extra: Partial<Job> = {}): Job => ({
  ...contract<Job>("examples/api/backtest_job/valid_queued.json"),
  job_id: JOB_ID,
  state,
  name: "",
  queue_position: state === "queued" ? 0 : null,
  ...extra,
});

export interface Server {
  submitted: StrategySpec[];
  optimizations: OptimizeSpec[];
  /** 改動類請求：方法、路徑尾段與本體。 */
  changes: string[];
  history: BacktestList["items"];
}

/** `replies` 依序回給輪詢；最後一個一直重複。 */
export async function serveBacktest(page: Page, replies: Job[], postError?: { status: number; detail: unknown }): Promise<Server> {
  const server: Server = { submitted: [], optimizations: [], changes: [], history: [] };
  const queue = [...replies];
  const current = (): Job => (queue.length > 1 ? (queue.shift() as Job) : (queue[0] as Job));
  await page.route("**/api/v2/strategies", (route) => route.fulfill({ json: CATALOG }));
  await page.route("**/api/v2/optimizations", (route) => {
    const spec = route.request().postDataJSON() as OptimizeSpec;
    server.optimizations.push(spec);
    if (postError) return route.fulfill({ status: postError.status, json: { detail: postError.detail } });
    return route.fulfill({ status: 202, json: job("queued", { kind: "optimization", spec }) });
  });
  await page.route(/\/api\/v2\/backtests(\/.*|\?.*)?$/, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const [, , , , id, action] = url.pathname.split("/");
    const method = request.method();
    if (!id && method === "POST") {
      server.submitted.push(request.postDataJSON() as StrategySpec);
      if (postError) return route.fulfill({ status: postError.status, json: { detail: postError.detail } });
      return route.fulfill({ status: 202, json: job("queued", { spec: server.submitted.at(-1) as StrategySpec }) });
    }
    if (!id) return route.fulfill({ json: { total: server.history.length, next_offset: null, items: server.history } satisfies BacktestList });
    if (action === "trades") {
      const symbol = url.searchParams.get("symbol");
      const items = TRADES.filter((t) => !symbol || t.symbol === symbol);
      return route.fulfill({ json: { job_id: id, total: items.length, offset: 0, limit: 5000, items } satisfies BacktestTrades });
    }
    if (method !== "GET") server.changes.push([method, action, request.postData()].filter(Boolean).join(" "));
    if (method === "DELETE") {
      server.history = server.history.filter((item) => item.job_id !== id);
      return route.fulfill({ status: 204 });
    }
    if (method === "PATCH") {
      server.history = server.history.map((item) => (item.job_id === id ? { ...item, ...(request.postDataJSON() as object) } : item));
      return route.fulfill({ json: job("done") });
    }
    return route.fulfill({ status: action === "cancel" ? 202 : 200, json: { ...current(), job_id: id } });
  });
  return server;
}
