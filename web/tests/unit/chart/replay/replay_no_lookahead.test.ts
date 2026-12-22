/** V6：重播畫面不得含 T 之後的任何資訊（計畫書 §1.6、§4.1）。 */
import { describe, expect, it } from "vitest";

import { bucketKey } from "../../../../src/chart/model/resample";
import type { ChartMarker } from "../../../../src/chart/port";
import { daysToIso, isoToDays, MISSING_PRICE } from "../../../../src/data";
import { ADJUSTS, daily, INTERVALS, output, replayAt, rewriteFuture, seeded, tradedDates } from "./replay_support";

const data = daily(11, 320);
const dates = tradedDates(data);
const markers: ChartMarker[] = dates.filter((_, i) => i % 9 === 0).map((date, i) => ({ date, kind: i % 2 ? "exit" : "entry", priceRaw: 90 + i }));

describe("改動 T 之後的價量與除權息事件，重播輸出逐值不變", () => {
  for (const interval of INTERVALS) {
    for (const adjust of ADJUSTS) {
      it(`${interval}・${adjust}`, () => {
        const random = seeded(interval.length * 100 + adjust.length);
        for (let round = 0; round < 12; round++) {
          const date = dates[30 + Math.floor(random() * (dates.length - 60))] as string;
          const other = rewriteFuture(data, date, 1000 + round);
          expect(other.columns.close).not.toEqual(data.columns.close);
          expect(other.meta.adjust_events).not.toEqual(data.meta.adjust_events);
          expect(output(other, replayAt(other, date, interval, adjust), interval, adjust, markers)).toEqual(
            output(data, replayAt(data, date, interval, adjust), interval, adjust, markers),
          );
        }
      });
    }
  }
});

describe("重播日的 K 棒", () => {
  it("只含 T（含）以前；標記也是", () => {
    for (const interval of INTERVALS) {
      const date = dates[150] as string;
      const { bars, markers: placed } = output(data, replayAt(data, date, interval, "none"), interval, "none", markers);
      expect(bars.at(-1)?.date).toBe(date);
      expect(placed.length).toBeGreaterThan(0);
      expect(placed.every(({ marker }) => marker.date <= date)).toBe(true);
    }
  });

  it("前復權：T 日收盤等於當時的真實價，不受之後的除權息影響", () => {
    for (const date of dates.slice(20, 300)) {
      const bar = replayAt(data, date, "1d", "forward").bars.at(-1);
      const row = data.columns.date.indexOf(isoToDays(date));
      expect(bar?.close).toBe((data.columns.close[row] as number) / 100);
    }
  });

  for (const interval of ["1w", "1mo"] as const) {
    it(`${interval}：T 所在的那根只由 T 以前的日K 組成（未完成）`, () => {
      const { columns } = data;
      let unfinished = 0;
      for (const date of dates.slice(100, 160)) {
        const day = isoToDays(date);
        const rows = [...columns.date.keys()].filter(
          (i) => (columns.date[i] as number) <= day && bucketKey(columns.date[i] as number, interval) === bucketKey(day, interval),
        );
        const traded = rows.filter((i) => columns.close[i] !== MISSING_PRICE);
        const bar = replayAt(data, date, interval, "none").bars.at(-1);
        expect(bar).toMatchObject({
          date,
          firstDate: daysToIso(columns.date[rows[0] as number] as number),
          open: (columns.open[traded[0] as number] as number) / 100,
          high: Math.max(...traded.map((i) => (columns.high[i] as number) / 100)),
          low: Math.min(...traded.map((i) => (columns.low[i] as number) / 100)),
          close: (columns.close[traded.at(-1) as number] as number) / 100,
          volumeShares: rows.reduce((sum, i) => sum + (columns.volumeShares[i] as number), 0),
        });
        const next = columns.date[(rows.at(-1) as number) + 1] as number;
        if (bucketKey(next, interval) === bucketKey(day, interval)) unfinished++;
      }
      expect(unfinished).toBeGreaterThan(20);
    });
  }

  it("暫值量只在走到那一天才標示", () => {
    const last = data.meta.provisional_volume_date as string;
    expect(replayAt(data, dates.at(-20) as string, "1mo", "none").bars.at(-1)?.provisional).toBe(false);
    expect(replayAt(data, last, "1mo", "none").bars.at(-1)?.provisional).toBe(true);
  });
});
