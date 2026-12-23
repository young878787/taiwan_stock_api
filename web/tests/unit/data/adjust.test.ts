import { describe, expect, it } from "vitest";
import { adjustColumns, backwardFactors, forwardFactors, forwardToRaw, rawToForward, type AdjustEvent } from "../../../src/data/adjust";
import { isoToDays } from "../../../src/data/columns";
import type { BarColumns } from "../../../src/data/columns";
import { contractJson } from "./fixtures";

interface Side {
  factor: number[];
  open: number[];
  high: number[];
  low: number[];
  close: number[];
}
interface Sample {
  bars: { date: string[]; open: number[]; high: number[]; low: number[]; close: number[] };
  events: AdjustEvent[];
  expected: { forward: Side; backward: Side; anchors_forward: { time: string; price_raw: number; display_price: number }[] };
}
const sample = contractJson<Sample>("fixtures/adjust/dividend_and_stock_dividend.json");

const close = (actual: ArrayLike<number>, expected: number[]) => {
  expect(actual.length).toBe(expected.length);
  expected.forEach((value, i) => {
    expect(Math.abs((actual[i] ?? NaN) - value)).toBeLessThanOrEqual(1e-9 * Math.max(1, Math.abs(value)));
  });
};

const scaled = (values: number[]) => Int32Array.from(values, (v) => Math.round(v * 100));
const columns = (): BarColumns => ({
  n: sample.bars.date.length,
  priceScale: 100,
  date: Int32Array.from(sample.bars.date, isoToDays),
  open: scaled(sample.bars.open),
  high: scaled(sample.bars.high),
  low: scaled(sample.bars.low),
  close: scaled(sample.bars.close),
  volumeShares: new Float64Array(sample.bars.date.length).fill(1000),
  turnoverTwd: new Float64Array(sample.bars.date.length).fill(100000),
});

describe("復權黃金樣本", () => {
  for (const mode of ["forward", "backward"] as const) {
    it(`${mode} 因子與開高低收`, () => {
      const cols = columns();
      const factors = mode === "forward" ? forwardFactors(cols.date, sample.events) : backwardFactors(cols.date, sample.events);
      close(factors, sample.expected[mode].factor);
      const adjusted = adjustColumns(cols, sample.events, mode);
      close(adjusted.factor, sample.expected[mode].factor);
      for (const key of ["open", "high", "low", "close"] as const) close(adjusted[key], sample.expected[mode][key]);
    });
  }

  it("事件順序不影響結果", () => {
    const cols = columns();
    close(forwardFactors(cols.date, [...sample.events].reverse()), sample.expected.forward.factor);
    close(backwardFactors(cols.date, [...sample.events].reverse()), sample.expected.backward.factor);
  });

  it("沒有事件時因子為 1", () => {
    close(forwardFactors(columns().date, []), new Array(10).fill(1));
  });

  it("缺值價格維持 NaN", () => {
    const cols = columns();
    cols.open[0] = -2147483648;
    expect(adjustColumns(cols, sample.events, "forward").open[0]).toBeNaN();
  });

  it("線條錨點 raw → forward → raw（含停牌日與未來日期）", () => {
    for (const a of sample.expected.anchors_forward) {
      close([rawToForward(a.price_raw, a.time, sample.events)], [a.display_price]);
      close([forwardToRaw(a.display_price, a.time, sample.events)], [a.price_raw]);
    }
  });

  it("同一 ex_date 兩筆或價格非正數時拋錯", () => {
    const first = sample.events[0] as AdjustEvent;
    expect(() => forwardFactors(columns().date, [first, first])).toThrow(/ex_date/);
    expect(() => rawToForward(10, "2026-06-01", [{ ...first, ref_price: 0 }])).toThrow(/正/);
  });
});
