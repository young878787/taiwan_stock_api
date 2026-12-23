/** 指標測試共用：黃金樣本讀取、合成 K 棒、效能量測案例。 */
import { readFileSync, readdirSync } from "node:fs";

import type { IndicatorBars, IndicatorParams } from "../../../src/indicators";

const FIXTURES = new URL("../../../../contracts/fixtures/indicators/", import.meta.url);

export interface GoldenResult {
  indicator: string;
  params: IndicatorParams;
  outputs: Record<string, (number | null)[]>;
}

export interface GoldenCase {
  case: string;
  bars: Required<Record<keyof IndicatorBars, number[]>>;
  results: GoldenResult[];
}

export function goldenCases(): GoldenCase[] {
  return readdirSync(FIXTURES)
    .filter((name) => name.endsWith(".json"))
    .sort()
    .map((name) => JSON.parse(readFileSync(new URL(name, FIXTURES), "utf8")) as GoldenCase);
}

/** 決定性的合成 K 棒（線性同餘亂數）；flat 區段讓 KD 的最高＝最低、RSI 零漲跌也被走到。 */
export function syntheticBars(count: number): Required<Record<keyof IndicatorBars, Float64Array>> {
  let state = 20261222;
  const uniform = (): number => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 2 ** 32;
  };
  const bars = {
    open: new Float64Array(count),
    high: new Float64Array(count),
    low: new Float64Array(count),
    close: new Float64Array(count),
    volume_shares: new Float64Array(count),
  };
  let prev = 100;
  for (let i = 0; i < count; i++) {
    const flat = i % 97 < 12;
    const close = flat ? prev : Math.round(prev * (1 + (uniform() - 0.5) * 0.06) * 100) / 100;
    const open = flat ? prev : Math.round(prev * (1 + (uniform() - 0.5) * 0.02) * 100) / 100;
    bars.open[i] = open;
    bars.close[i] = close;
    bars.high[i] = Math.max(open, close) + (flat ? 0 : uniform() * 1.5);
    bars.low[i] = Math.min(open, close) - (flat ? 0 : uniform() * 1.5);
    bars.volume_shares[i] = 500_000 + Math.floor(uniform() * 5_000_000);
    prev = close;
  }
  return bars;
}

/** 效能預算的根數。 */
export const PERF_BARS = 5000;

/** 各指標視窗取目錄上限的參數（最壞情況）。 */
export const MAX_PARAMS: Record<string, IndicatorParams> = {
  sma: { n: 500 },
  ema: { n: 500 },
  boll: { n: 500 },
  macd: { fast: 200, slow: 500, signal: 200 },
  rsi: { n: 200 },
  kd: { n: 200, k_smooth: 50, d_smooth: 50 },
  vol_ma: { short: 500, long: 500 },
  bias: { n: 500 },
  wr: { n: 200 },
  atr: { n: 200 },
  dmi: { n: 200, adx_smooth: 200 },
  obv: {},
};
