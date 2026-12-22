/** 假 API 的回應內容：以 `contracts/api` 的合規範例為底（只有型別匯入，可用 node 直接執行輸出檢查）。 */
import { readFileSync } from "node:fs";

import type { AlertsResponse, ChipsResponse, JobRunsResponse, LogsResponse, MarketCapResponse, QuotesResponse, SymbolListResponse, SystemStatus } from "../../../src/data";

const example = <T>(name: string): T =>
  JSON.parse(readFileSync(new URL(`../../../../contracts/examples/api/${name}.json`, import.meta.url), "utf-8")) as T;

type Item = SymbolListResponse["symbols"][number];

export function symbolList(): SymbolListResponse {
  const base = example<SymbolListResponse>("symbol_list/valid_small");
  const listed = base.symbols[0] as Item;
  const stock = (symbol: string, name: string): Item => ({ ...listed, symbol, name, industry: null, list_date: null });
  return { ...base, symbols: [...base.symbols, stock("2317", "鴻海"), stock("2303", "聯電"), stock("2454", "聯發科")] };
}

/** 日K 合成資料（chart_mock 的 synthetic 600 根）的最後一天。 */
export const LAST = "2008-04-18";

/** 9999 查無；其餘漲跌由代碼決定，順序固定可斷言。 */
export function quotes(symbols: readonly string[]): QuotesResponse {
  const known = symbols.filter((symbol) => symbol !== "9999");
  return {
    schema_version: 1,
    data_version: "2026-12-18+3f2a9c1d",
    missing: symbols.filter((symbol) => symbol === "9999"),
    quotes: known.map((symbol) => {
      const change = ((Number.parseInt(symbol, 10) % 7) - 3) / 2;
      return {
        symbol,
        date: LAST,
        close: 100 + change,
        base: 100,
        change,
        change_pct: change,
        volume_shares: Number.parseInt(symbol, 10) * 10_000,
        avg_volume_30d_shares: 20_000_000,
        ex_dividend: false,
        provisional: false,
      };
    }),
  };
}

const DATES = ["2008-04-11", "2008-04-14", "2008-04-15", "2008-04-16", "2008-04-17", LAST];

export function chips(symbol: string, kind: string): ChipsResponse {
  const base = { schema_version: 1 as const, symbol, data_version: "2026-12-18+3f2a9c1d" };
  const column = (values: number[]) => values.map((lots) => lots * 1000);
  const zero = column([0, 0, 0, 0, 0, 0]);
  if (kind === "institutional") {
    return {
      ...base,
      kind: "institutional",
      columns: {
        date: DATES,
        foreign_buy: column([900, 5200, 3100, 800, 4100, 6234]),
        foreign_sell: column([1000, 2000, 4000, 2600, 3000, 2000]),
        investment_trust_buy: column([10, 0, 120, 300, 80, 0]),
        investment_trust_sell: column([0, 40, 20, 0, 0, 65]),
        dealer_buy: column([100, 200, 100, 50, 90, 30]),
        dealer_sell: column([90, 100, 300, 60, 40, 530]),
      },
    };
  }
  return {
    ...base,
    kind: "margin",
    columns: {
      date: DATES,
      margin_balance: column([25000, 25110, 25040, 25300, 25210, 25480]),
      margin_buy: zero,
      margin_sell: zero,
      short_balance: column([310, 301, 298, 305, 320, 312]),
      short_sell: zero,
      short_cover: zero,
    },
  };
}

export const marketCap = (): MarketCapResponse => example<MarketCapResponse>("market_cap/valid_all");

export function status(light: SystemStatus["overall"]): SystemStatus {
  const base = example<SystemStatus>("system_status/valid_yellow");
  if (light === "yellow") return base;
  if (light === "green") return { ...base, overall: "green", reasons: [], open_alerts: 0 };
  return {
    ...base,
    overall: "red",
    tables: base.tables.map((t) => (t.table === "daily" ? { ...t, lag_trading_days: 1, light: "red" as const } : t)),
    jobs: [
      ...base.jobs,
      {
        job: "margin",
        last_state: "failed",
        last_run_id: "r-20261217-margin-08",
        last_success_at: null,
        last_failure_at: "2026-12-17T23:30:00+08:00",
      },
    ],
    reasons: [{ rule: "job_failed", light: "red", detail: "margin 2026-12-17 超過截止仍未成功" }],
  };
}

export const jobRuns = (): JobRunsResponse => example<JobRunsResponse>("job_runs/valid_two_runs");
export const alerts = (): AlertsResponse => example<AlertsResponse>("alerts/valid_open");

/** 內容含 HTML 字樣：畫面必須當純文字呈現。 */
export const HOSTILE = '<img src=x onerror="window.__pwned=1">';

/** `job` 比照伺服器篩選。 */
export function logs(truncated: boolean, job: string | null): LogsResponse {
  const base = example<LogsResponse>("logs/valid_one");
  const first = base.events[0] as LogsResponse["events"][number];
  const events: LogsResponse["events"] = [
    { ...first, run_id: "r-20261217-margin-08", job: "margin" },
    {
      ...first,
      ts: "2026-12-17T23:30:00.000+08:00",
      level: "ERROR",
      event: "gate_failed",
      msg: HOSTILE,
      error_type: "quality_gate",
      job: "prices",
      run_id: "r-20261217-margin-08",
      exc: `Traceback\n  ${HOSTILE}`,
    },
  ];
  return { truncated, events: events.filter((event) => !job || event.job === job) };
}
