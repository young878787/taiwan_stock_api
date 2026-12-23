/** V11：改動重播日之後的籌碼、比較標的、除權息，籌碼、比較與標記逐值不變。 */
import { describe, expect, it } from "vitest";

import { chipsRows, chipsSource } from "../../../src/chart/model/extras/chips";
import { compareBase, compareChange, compareCloses } from "../../../src/chart/model/extras/compare";
import { placeEvents } from "../../../src/chart/model/extras/events";
import type { AdjustView, DailyInterval, ChipsPane } from "../../../src/chart/port";
import { daysToIso } from "../../../src/data";
import { ADJUSTS, daily, INTERVALS, replayAt, rewriteFuture, seeded, tradedDates, type Daily } from "../chart/replay/replay_support";

const main = daily(11, 320);
const other = daily(23, 300, "2025-02-10");
const dates = tradedDates(main);

type Institutional = Extract<ChipsPane["data"], { foreign_buy: unknown }>;
type Margin = Extract<ChipsPane["data"], { margin_balance: unknown }>;

/** 約一成缺值；公布到倒數第二天為止。 */
function chipsOf(seed: number): { institutional: Institutional; margin: Margin } {
  const random = seeded(seed);
  const date = Array.from(main.columns.date.slice(0, -1), daysToIso);
  const column = () => date.map(() => (random() < 0.1 ? null : Math.round(random() * 1e6)));
  return {
    institutional: { date, foreign_buy: column(), foreign_sell: column(), investment_trust_buy: column(), investment_trust_sell: column(), dealer_buy: column(), dealer_sell: column() },
    margin: { date, margin_balance: column(), margin_buy: column(), margin_sell: column(), short_balance: column(), short_sell: column(), short_cover: column() },
  };
}

/** 重播日當天的籌碼還沒公布（實際的常態）：公布進度只能講到前一天，不能從之後的資料看出來。 */
function unpublishedOn<T extends Institutional | Margin>(data: T, date: string): T {
  const at = data.date.indexOf(date);
  return Object.fromEntries(
    Object.entries(data).map(([name, column]) => [name, (column as (string | number | null)[]).map((v, i) => (name !== "date" && i === at ? null : v))]),
  ) as T;
}

/** 重播日之後的值全部換成另一組，之後的日期刪掉 1－keepRate。 */
function rewriteChips<T extends Institutional | Margin>(data: T, date: string, seed: number, keepRate: number): T {
  const random = seeded(seed);
  const keep = data.date.map((d) => d <= date || random() < keepRate);
  return Object.fromEntries(
    Object.entries(data).map(([name, column]) => [
      name,
      (column as (string | number | null)[]).map((v, i) => (name === "date" || (data.date[i] as string) <= date ? v : Math.round(random() * 1e7))).filter((_, i) => keep[i]),
    ]),
  ) as T;
}

function outputs(mainData: Daily, otherData: Daily, chips: ReturnType<typeof chipsOf>, date: string, interval: DailyInterval, adjust: AdjustView) {
  const { bars, events } = replayAt(mainData, date, interval, adjust);
  const context = { bars, interval, columns: mainData.columns, asOf: date };
  const closes = compareCloses({ bars: otherData.columns, meta: otherData.meta }, { bars, interval, adjust, asOf: date });
  return {
    institutional: chipsRows(chipsSource({ kind: "institutional", data: chips.institutional }), "total", context),
    margin: chipsRows(chipsSource({ kind: "margin", data: chips.margin }), "margin_balance", context),
    compare: [0, Math.floor(bars.length / 2)].map((from) => {
      const base = compareBase(closes, from, bars.length);
      return { base, values: bars.map((_, i) => compareChange(closes, base, i)) };
    }),
    marks: placeEvents(events, bars),
  };
}

describe("改動 T 之後的資料，籌碼、比較、標記逐值不變", () => {
  const published = chipsOf(5);
  for (const interval of INTERVALS) {
    for (const adjust of ADJUSTS) {
      it(`${interval}・${adjust}`, () => {
        const random = seeded(interval.length * 31 + adjust.length);
        for (let round = 0; round < 10; round++) {
          const date = dates[60 + Math.floor(random() * (dates.length - 90))] as string;
          const chips = { institutional: unpublishedOn(published.institutional, date), margin: unpublishedOn(published.margin, date) };
          // 單數輪之後完全沒有資料
          const keepRate = round % 2 ? 0 : 0.5;
          const changed = {
            institutional: rewriteChips(chips.institutional, date, 70 + round, keepRate),
            margin: rewriteChips(chips.margin, date, 90 + round, keepRate),
          };
          const expected = outputs(main, other, chips, date, interval, adjust);
          expect(outputs(rewriteFuture(main, date, 300 + round), rewriteFuture(other, date, 400 + round), changed, date, interval, adjust)).toEqual(expected);
          expect(expected.margin.at(-1)?.through).toBeDefined();
          expect(expected.compare[0]?.values.some((v) => v !== null)).toBe(true);
          expect(expected.marks.flatMap((m) => m.events).every((e) => e.ex_date <= date)).toBe(true);
        }
      });
    }
  }
});
