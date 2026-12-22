/** 比較的算法（計畫書 §1.4、V6）：樣本以手算對照。 */
import { describe, expect, it } from "vitest";

import { alignCloses, compareBase, compareChange } from "../../../src/chart/model/extras/compare";
import { buildBars } from "../../../src/chart/model/series";
import { isoToDays, MISSING_PRICE, type AdjustEvent, type BarColumns } from "../../../src/data";
import type { AdjustView, ChartInterval } from "../../../src/chart/port";

/** 0＝停牌（有列無價）；沒列出的日期＝沒有那一列。 */
function barsOf(rows: [string, number][], { interval = "1d", adjust = "none", events = [] }: { interval?: ChartInterval; adjust?: AdjustView; events?: AdjustEvent[] } = {}) {
  const price = () => Int32Array.from(rows, ([, close]) => (close === 0 ? MISSING_PRICE : Math.round(close * 100)));
  const columns: BarColumns = {
    n: rows.length,
    priceScale: 100,
    date: Int32Array.from(rows, ([date]) => isoToDays(date)),
    open: price(),
    high: price(),
    low: price(),
    close: price(),
    volumeShares: new Float64Array(rows.length),
    turnoverTwd: new Float64Array(rows.length),
  };
  return buildBars(columns, { adjust_events: events as never, provisional_volume_date: null }, adjust, interval);
}

const DAYS = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"];
const main = barsOf(DAYS.map((date, i) => [date, 100 + i]));

/** 從第 from 根起算，各根的漲跌（%）。 */
function changes(rows: [string, number][], from: number) {
  const closes = alignCloses(main, barsOf(rows), "1d");
  const base = compareBase(closes, from, main.length);
  return { since: base.since, values: main.map((_, i) => compareChange(closes, base, i)).map((v) => (v === null ? null : v * 100)) };
}
const near = (actual: (number | null)[], expected: (number | null)[]) => {
  expect(actual).toHaveLength(expected.length);
  expected.forEach((value, i) => (value === null ? expect(actual[i]).toBeNull() : expect(Math.abs((actual[i] as number) - value)).toBeLessThanOrEqual(1e-9)));
};

describe("比較值＝收盤÷基準日收盤−1", () => {
  const steady: [string, number][] = DAYS.map((date, i) => [date, [50, 55, 60, 45, 100][i] as number]);

  it("基準日是畫面最左一根；捲動後改以新的最左一根重算", () => {
    near(changes(steady, 0).values, [0, 10, 20, -10, 100]);
    near(changes(steady, 1).values, [-100 / 11, 0, 100 / 11, -200 / 11, 900 / 11]);
    near(changes(steady, 3).values, [100 / 9, 200 / 9, 100 / 3, 0, 1100 / 9]);
  });

  it("停牌：當日沒有點；基準日停牌時取其前最近一個收盤", () => {
    const halted: [string, number][] = [["2026-12-07", 40], ["2026-12-08", 0], ["2026-12-10", 50], ["2026-12-11", 30]];
    const at = changes(halted, 1);
    expect(at.since).toBeNull();
    near(at.values, [0, null, null, 25, -25]);
  });

  it("基準日以前的收盤在主標的沒有交易的日子：仍可當基準", () => {
    near(changes([["2026-12-04", 20], ["2026-12-09", 30]], 0).values, [null, null, 50, null, null]);
  });

  it("上市較晚：第一個可見收盤為 0%，並標出起算日", () => {
    const late: [string, number][] = [["2026-12-09", 80], ["2026-12-10", 100], ["2026-12-11", 60]];
    const at = changes(late, 1);
    expect(at.since).toBe(2);
    near(at.values, [null, null, 0, 25, -25]);
    expect(changes(late, 3).since).toBeNull();
  });

  it("畫面內還沒上市：沒有基準也沒有值", () => {
    const closes = alignCloses(main, barsOf([["2026-12-11", 60]]), "1d");
    const base = compareBase(closes, 0, 3);
    expect(base.since).toBeNull();
    expect(main.map((_, i) => compareChange(closes, base, i))).toEqual([null, null, null, null, null]);
  });
});

it("週 K：同一週的收盤對齊，最後交易日不同也算同一根", () => {
  const weekly = barsOf([["2026-12-04", 10], ["2026-12-11", 12], ["2026-12-18", 15]], { interval: "1w" });
  const other = barsOf([["2026-12-03", 100], ["2026-12-10", 110], ["2026-12-18", 90]], { interval: "1w" });
  const closes = alignCloses(weekly, other, "1w");
  expect([...closes.close]).toEqual([100, 110, 90]);
});

it("前復權：除息跳空不算下跌", () => {
  const rows: [string, number][] = [["2026-12-07", 100], ["2026-12-08", 95]];
  const events: AdjustEvent[] = [{ ex_date: "2026-12-08", prev_close: 100, ref_price: 95, kind: "cash_dividend" }];
  const change = (adjust: AdjustView) => {
    const closes = alignCloses(main.slice(0, 2), barsOf(rows, { adjust, events }), "1d");
    return compareChange(closes, compareBase(closes, 0, 2), 1) as number;
  };
  expect(change("none")).toBeCloseTo(-0.05, 9);
  expect(change("forward")).toBeCloseTo(0, 9);
});
