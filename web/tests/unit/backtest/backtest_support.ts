/** 回測前端測試共用：積木目錄與範例直接讀 contracts/，和伺服器的輸出同一份。 */
import { readFileSync } from "node:fs";

import type { BacktestJob, BacktestResult, StrategyCatalog, StrategySpec } from "../../../src/data";
import type { Trade } from "../../../src/backtest/format";

const CONTRACTS = new URL("../../../../contracts/", import.meta.url);
export const contract = <T>(path: string): T => JSON.parse(readFileSync(new URL(path, CONTRACTS), "utf-8")) as T;

export const CATALOG = contract<StrategyCatalog>("strategy_blocks.json");
export const FULL_SPEC = contract<StrategySpec>("examples/strategy_spec/valid_portfolio_full.json");
export const RESULT = contract<BacktestResult>("examples/api/backtest_result/valid_open_position.json");
export const TRADES = contract<{ items: Trade[] }>("examples/api/backtest_trades/valid_closed_and_open.json").items;

export const PRESET = { symbol: "2330", start: "2021-12-24", end: "2026-12-24" };

export const SPEC: StrategySpec = {
  schema_version: 2,
  universe: { block: "symbols", params: { symbols: ["2330"] } },
  period: { start: "2024-01-02", end: "2024-12-31" },
  entry: { block: "ema_cross", params: { fast: 12, slow: 26 } },
};

export const job = (state: BacktestJob["state"], extra: Partial<BacktestJob> = {}): BacktestJob => ({
  job_id: "44444444-4444-4444-8444-444444444444",
  kind: "backtest",
  state,
  name: "",
  legacy: false,
  pinned: false,
  submitted_at: "2026-12-25T10:00:00+08:00",
  started_at: null,
  finished_at: null,
  request_id: null,
  data_version: "2026-12-24+3f2a9c1d",
  queue_position: state === "queued" ? 0 : null,
  progress: null,
  spec: SPEC,
  error: null,
  result: null,
  ...extra,
});
