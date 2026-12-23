import { describe, expect, it } from "vitest";

import { buildBars } from "../../../src/chart/model/series";
import { resample, type DailySeries } from "../../../src/chart/model/resample";
import { daysToIso, isoToDays } from "../../../src/data/columns";
import { close, columnsOf, sample, type Expected } from "./chart_support";

const toSeries = (): DailySeries => {
  const nullable = (values: (number | null)[]) => Float64Array.from(values, (v) => v ?? NaN);
  const { bars } = sample();
  return {
    date: Int32Array.from(bars.date, isoToDays),
    open: nullable(bars.open),
    high: nullable(bars.high),
    low: nullable(bars.low),
    close: nullable(bars.close),
    volumeShares: nullable(bars.volume_shares),
    turnoverTwd: nullable(bars.turnover_twd),
  };
};

const provisionalDays = isoToDays(sample().provisional_volume_date);

describe("resample 對照 contracts/fixtures/resample", () => {
  for (const interval of ["1w", "1mo"] as const) {
    it(`原始價 ${interval}：全部欄位一致`, () => {
      const out = resample(toSeries(), interval, provisionalDays);
      const expected: Expected = sample().expected.none[interval];
      expect(Array.from(out.date, daysToIso)).toEqual(expected.date);
      expect(Array.from(out.firstDate, daysToIso)).toEqual(expected.first_date);
      close(out.open, expected.open);
      close(out.high, expected.high);
      close(out.low, expected.low);
      close(out.close, expected.close);
      close(out.volumeShares, expected.volume_shares, 0);
      close(out.turnoverTwd, expected.turnover_twd, 0);
      expect(out.provisional).toEqual(expected.provisional);
    });
  }

  it("日 K 不變動", () => {
    const daily = toSeries();
    const out = resample(daily, "1d", provisionalDays);
    expect(out.date).toEqual(daily.date);
    expect(out.firstDate).toEqual(daily.date);
    expect(out.provisional.filter(Boolean)).toHaveLength(1);
  });

  it("日期必須嚴格遞增", () => {
    const daily = toSeries();
    daily.date.reverse();
    expect(() => resample(daily, "1w", null)).toThrow(/遞增/);
  });
});

describe("buildBars：復權、重採樣、剔除無成交", () => {
  for (const adjust of ["none", "forward"] as const) {
    for (const interval of ["1w", "1mo"] as const) {
      it(`${adjust} ${interval}：等於樣本去掉整桶無成交的列`, () => {
        const bars = buildBars(columnsOf(sample().bars), metaOf(), adjust, interval);
        const expected = sample().expected[adjust][interval];
        const traded = expected.date.map((_, i) => i).filter((i) => expected.close[i] !== null);
        expect(bars.map((b) => b.date)).toEqual(traded.map((i) => expected.date[i]));
        expect(bars.map((b) => b.firstDate)).toEqual(traded.map((i) => expected.first_date[i]));
        for (const key of ["open", "high", "low", "close"] as const) {
          close(bars.map((b) => b[key]), traded.map((i) => expected[key][i] as number));
        }
        close(bars.map((b) => b.volumeShares), traded.map((i) => expected.volume_shares[i] as number), 0);
      });
    }
  }

  it("日 K 剔除無成交列（該日沒有 K 棒）", () => {
    const bars = buildBars(columnsOf(sample().bars), metaOf(), "none", "1d");
    const { date, close: closes } = sample().bars;
    expect(bars.map((b) => b.date)).toEqual(date.filter((_, i) => closes[i] !== null));
    expect(bars.every((b) => Number.isFinite(b.close))).toBe(true);
  });
});

function metaOf() {
  const s = sample();
  return { adjust_events: s.events, provisional_volume_date: s.provisional_volume_date };
}
