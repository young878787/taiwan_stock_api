/** 圖表測試共用：讀 contracts/ 樣本與組欄式 K 棒。 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect } from "vitest";

import type { AdjustEvent } from "../../../src/data/adjust";
import { isoToDays, type BarColumns } from "../../../src/data/columns";
import { MISSING_PRICE } from "../../../src/data/kbr1";

const CONTRACTS = new URL("../../../../contracts/", import.meta.url);

export const contractJson = <T>(path: string): T =>
  JSON.parse(readFileSync(fileURLToPath(new URL(path, CONTRACTS)), "utf-8")) as T;

export interface SampleBars {
  date: string[];
  open: (number | null)[];
  high: (number | null)[];
  low: (number | null)[];
  close: (number | null)[];
  volume_shares: (number | null)[];
  turnover_twd: (number | null)[];
}

export interface Expected {
  date: string[];
  first_date: string[];
  open: (number | null)[];
  high: (number | null)[];
  low: (number | null)[];
  close: (number | null)[];
  volume_shares: (number | null)[];
  turnover_twd: (number | null)[];
  provisional: boolean[];
}

interface Resample {
  bars: SampleBars;
  events: (AdjustEvent & { kind: "cash_dividend" })[];
  provisional_volume_date: string;
  expected: Record<"none" | "forward", Record<"1w" | "1mo", Expected>>;
}

export const sample = (): Resample => contractJson<Resample>("fixtures/resample/weekly_monthly.json");

export interface AdjustSample {
  bars: { date: string[]; open: number[]; high: number[]; low: number[]; close: number[] };
  events: (AdjustEvent & { kind: "cash_dividend" })[];
  expected: { anchors_forward: { time: string; price_raw: number; display_price: number }[] };
}

export const adjustSample = (): AdjustSample => contractJson("fixtures/adjust/dividend_and_stock_dividend.json");

export function columnsOf(bars: {
  date: string[];
  open: (number | null)[];
  high: (number | null)[];
  low: (number | null)[];
  close: (number | null)[];
  volume_shares?: (number | null)[];
  turnover_twd?: (number | null)[];
}): BarColumns {
  const n = bars.date.length;
  const prices = (values: (number | null)[]) =>
    Int32Array.from(values, (v) => (v === null ? MISSING_PRICE : Math.round(v * 100)));
  const amounts = (values: (number | null)[] | undefined) =>
    values ? Float64Array.from(values, (v) => v ?? NaN) : new Float64Array(n).fill(1000);
  return {
    n,
    priceScale: 100,
    date: Int32Array.from(bars.date, isoToDays),
    open: prices(bars.open),
    high: prices(bars.high),
    low: prices(bars.low),
    close: prices(bars.close),
    volumeShares: amounts(bars.volume_shares),
    turnoverTwd: amounts(bars.turnover_twd),
  };
}

/** 逐值比對；null／NaN 必須對上。tolerance 為 0 時要求完全相等。 */
export function close(actual: ArrayLike<number>, expected: (number | null)[], tolerance = 1e-9): void {
  expect(actual.length).toBe(expected.length);
  expected.forEach((value, i) => {
    const got = actual[i] as number;
    if (value === null) expect(Number.isNaN(got), `第 ${i} 根應為缺值，得到 ${got}`).toBe(true);
    else expect(Math.abs(got - value), `第 ${i} 根 ${got} ≠ ${value}`).toBeLessThanOrEqual(tolerance * Math.max(1, Math.abs(value)));
  });
}
