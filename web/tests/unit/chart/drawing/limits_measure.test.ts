import { describe, expect, it } from "vitest";

import { limitPrices } from "../../../../src/chart/model/drawing/limits";
import { measureLabels, measureStats } from "../../../../src/chart/model/drawing/measure";
import { createTimeline } from "../../../../src/chart/model/timeline";
import { days, weekdays, type Day } from "./drawing_support";

const series = (start: string, closes: number[]) => {
  const dates = weekdays(closes.length, start);
  return { dates, bars: days(closes.map((c, i): Day => [dates[i] as string, c, c, c])), timeline: createTimeline(dates, "1d") };
};

describe("漲跌停價", () => {
  it("10%，往內取到檔位", () => {
    // 前收 102：漲停 112.2 → 112（0.5 一檔）；跌停 91.8 → 91.8（0.1 一檔）
    const { dates, bars, timeline } = series("2026-06-01", [1, 1, 1, 1, 1, 1, 102, 100]);
    expect(limitPrices(dates[7] as string, bars, timeline, [])).toEqual({ base: 102, up: 112, down: 91.8, exDividend: false });
  });

  it("前收 9.99 的漲停跨檔位；2015-06-01 前為 7%", () => {
    const recent = series("2026-06-01", [1, 1, 1, 1, 1, 9.99, 10]);
    // 10.989 → 10.95、8.991 → 9.00
    expect(limitPrices(recent.dates[6] as string, recent.bars, recent.timeline, [])).toMatchObject({ up: 10.95, down: 9 });
    const old = series("2015-05-22", [1, 1, 1, 1, 1, 100, 100]);
    expect(old.dates.slice(5)).toEqual(["2015-05-29", "2015-06-01"]);
    expect(limitPrices("2015-05-29", series("2015-05-22", [1, 1, 1, 1, 100, 100]).bars, old.timeline, [])).toMatchObject({ up: 107, down: 93 });
    expect(limitPrices("2015-06-01", old.bars, old.timeline, [])).toMatchObject({ up: 110, down: 90 });
  });

  it("除息日以參考價為基準；下一個交易日也算得出；更晚或資料開頭不猜", () => {
    const { dates, bars, timeline } = series("2026-06-01", [1, 1, 1, 1, 1, 100, 95]);
    const event = { ex_date: dates[6] as string, prev_close: 100, ref_price: 95 };
    expect(limitPrices(dates[6] as string, bars, timeline, [event])).toEqual({ base: 95, up: 104.5, down: 85.5, exDividend: true });
    expect(limitPrices("2026-06-10", bars, timeline, [event])).toMatchObject({ base: 95, exDividend: false });
    expect(limitPrices("2026-06-11", bars, timeline, [event])).toBeNull();
    expect(limitPrices(dates[4] as string, bars, timeline, [])).toBeNull();
  });
});

describe("量尺", () => {
  const { dates, bars } = series("2026-06-01", [100, 101, 102, 103, 104, 105]);
  const points = (a: number, b: number) =>
    [a, b].map((i) => ({ time: dates[i] as string, price_raw: 100 + i })) as [{ time: string; price_raw: number }, { time: string; price_raw: number }];
  const placed = (a: number, b: number) => [a, b].map((i) => ({ dataIndex: i, value: 100 + i })) as [{ dataIndex: number; value: number }, { dataIndex: number; value: number }];

  it("價差、漲跌幅、根數、日曆天數（跨週末）與含兩端的成交量", () => {
    const stats = measureStats(points(0, 5), placed(0, 5), bars, "none", []);
    expect(stats).toMatchObject({ change: 5, bars: 5, days: 7, volumeShares: 6000, excludesDividend: false });
    expect(stats.changePct).toBeCloseTo(5, 9);
    expect(measureLabels(stats)).toEqual(["+5.00（+5.00%）", "5 根，7 天", "量 6 張"]);
  });

  it("由右往左量：根數、天數與價差為負，成交量不變", () => {
    const stats = measureStats(points(5, 0), placed(5, 0), bars, "none", []);
    expect(stats).toMatchObject({ change: -5, bars: -5, days: -7, volumeShares: 6000 });
  });

  it("原始價跨除息日標未含息；前復權或沒跨到不標", () => {
    const event = { ex_date: dates[3] as string, prev_close: 102, ref_price: 100 };
    const on = (a: number, b: number, adjust: "none" | "forward") => measureStats(points(a, b), placed(a, b), bars, adjust, [event]).excludesDividend;
    expect(on(0, 5, "none")).toBe(true);
    expect(on(5, 0, "none")).toBe(true);
    expect(on(2, 3, "none")).toBe(true);
    expect(on(3, 5, "none")).toBe(false);
    expect(on(0, 5, "forward")).toBe(false);
    expect(measureLabels(measureStats(points(0, 5), placed(0, 5), bars, "none", [event]))[0]).toContain("未含息");
  });

  it("量缺值或整段在未來：成交量不顯示數字", () => {
    const missing = bars.map((bar, i) => (i === 2 ? { ...bar, volumeShares: NaN } : bar));
    expect(measureStats(points(0, 5), placed(0, 5), missing, "none", []).volumeShares).toBeNull();
    const future = measureStats(points(0, 5), placed(20, 25), bars, "none", []);
    expect(measureLabels(future)[2]).toBe("量 —");
  });
});
