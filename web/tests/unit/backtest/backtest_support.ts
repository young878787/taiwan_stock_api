/** 回測前端測試共用：`GET /api/v2/strategies` 的樣子（與伺服器輸出同形）與一份回測結果。 */
import type { BacktestJob, BacktestResult, StrategiesResponse, StrategySpec } from "../../../src/data";

const period = (value: number) => ({ type: "integer", minimum: 1, maximum: 500, default: value });

export const TEMPLATES: StrategiesResponse["templates"] = [
  {
    id: "ema_cross",
    title: "EMA 交叉",
    description: "EMA(fast) > EMA(slow) 時持有",
    params_schema: {
      type: "object",
      required: ["fast", "slow"],
      additionalProperties: false,
      properties: { fast: period(12), slow: period(26) },
      "x-constraints": [["fast", "<", "slow"]],
    },
  },
  {
    id: "macd_cross",
    title: "MACD 交叉",
    description: "MACD",
    params_schema: {
      type: "object",
      required: ["fast", "slow", "signal", "rule"],
      properties: {
        fast: { type: "integer", minimum: 1, maximum: 200, default: 12 },
        slow: { type: "integer", minimum: 2, maximum: 500, default: 26 },
        signal: { type: "integer", minimum: 1, maximum: 200, default: 9 },
        rule: { enum: ["dif_above_signal", "dif_above_zero"], default: "dif_above_signal" },
      },
      "x-constraints": [["fast", "<", "slow"]],
    },
  },
  {
    id: "rsi_band",
    title: "RSI 區間",
    description: "RSI",
    params_schema: {
      type: "object",
      required: ["n", "buy_below", "sell_above"],
      properties: {
        n: { type: "integer", minimum: 1, maximum: 200, default: 14 },
        buy_below: { type: "number", exclusiveMinimum: 0, exclusiveMaximum: 100, default: 30 },
        sell_above: { type: "number", exclusiveMinimum: 0, exclusiveMaximum: 100, default: 70 },
      },
      "x-constraints": [["buy_below", "<", "sell_above"]],
    },
  },
];

export const SPEC: StrategySpec = {
  schema_version: 1,
  template: "ema_cross",
  params: { fast: 12, slow: 26 },
  symbol: "2330",
  start: "2024-01-02",
  end: "2024-12-31",
};

const metrics = (total: number) => ({
  total_return: total,
  annual_return: total / 2,
  sharpe: 0.5,
  max_drawdown: 0.2,
  volatility: 0.25,
  trade_count: 4,
  win_rate: 0.52,
  exposure: 0.6,
});

export const RESULT: BacktestResult = {
  schema_version: 1,
  data_version: "2024-12-31+0123abcd",
  spec_hash: "ab".repeat(32),
  symbol: "2330",
  category: "stock",
  period: { start: "2024-01-02", end: "2024-01-08", bars: 5 },
  conventions: {
    execution: "signal_t_close_effective_t1",
    returns: "backward_adjusted_total_return",
    benchmark: "taiex_total_return",
    direction: "long_only",
  },
  costs_applied: [
    {
      effective_from: "2017-04-28",
      effective_to: null,
      commission_rate: 0.001425,
      sell_tax_rate: 0.003,
      slippage_bps: 0,
      status: "enacted",
    },
  ],
  metrics: {
    net: metrics(0.1),
    gross: metrics(0.12),
    buy_and_hold: metrics(0.08),
    benchmark: metrics(0.05),
    excess_annual_return_net: 0.025,
  },
  equity: {
    date: ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"],
    net: [1, 1.02, 1.05, 1.04, 1.1],
    gross: [1, 1.03, 1.06, 1.05, 1.12],
    buy_and_hold: [1, 1.01, 1.04, 1.03, 1.08],
    benchmark: [1, 1.01, null, 1.03, 1.05],
  },
  trades: [
    {
      entry_date: "2024-01-03",
      entry_price_raw: 593,
      exit_date: "2024-01-05",
      exit_price_raw: 601,
      holding_days: 2,
      return_gross: 0.0135,
      return_net: 0.0076,
      status: "closed",
    },
    {
      entry_date: "2024-01-08",
      entry_price_raw: 605,
      exit_date: null,
      exit_price_raw: 605,
      holding_days: 0,
      return_gross: 0,
      return_net: -0.001425,
      status: "open",
    },
  ],
  limitations: ["漲跌停無法成交未建模。"],
};

export const job = (state: BacktestJob["state"], extra: Partial<BacktestJob> = {}): BacktestJob => ({
  job_id: "44444444-4444-4444-8444-444444444444",
  state,
  spec: SPEC,
  ...extra,
});
