/** 假 API 的回應內容：以 `contracts/api` 的合規範例為底（只有型別匯入，可用 node 直接執行輸出檢查）。 */
import { readFileSync } from "node:fs";

import type { AlertsResponse, JobRunsResponse, LogsResponse, SymbolListResponse, SystemStatus } from "../../../src/data";

const example = <T>(name: string): T =>
  JSON.parse(readFileSync(new URL(`../../../../contracts/examples/api/${name}.json`, import.meta.url), "utf-8")) as T;

type Item = SymbolListResponse["symbols"][number];

export function symbolList(): SymbolListResponse {
  const base = example<SymbolListResponse>("symbol_list/valid_small");
  const listed = base.symbols[0] as Item;
  const stock = (symbol: string, name: string): Item => ({ ...listed, symbol, name, industry: null, list_date: null });
  return { ...base, symbols: [...base.symbols, stock("2317", "鴻海"), stock("2303", "聯電"), stock("2454", "聯發科")] };
}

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
