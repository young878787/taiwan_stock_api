/** 籌碼副圖的數值（計畫書 §1.4、V5）。 */
import { describe, expect, it } from "vitest";

import { chipsRows, chipsSource, type ChipsContext } from "../../../src/chart/model/extras/chips";
import type { ChipsPane, ChipsSeries } from "../../../src/chart/port";
import { buildBars } from "../../../src/chart/model/series";
import { isoToDays, MISSING_PRICE, type BarColumns } from "../../../src/data";
import { chipsText } from "../../../src/ui/extras/chips_legend";

type Column = (number | null)[];
type Data = NonNullable<ChipsPane["data"]>;

const institutional = (date: string[], foreign: [Column, Column], trust: [Column, Column], dealer: [Column, Column]): Data => ({
  date,
  foreign_buy: foreign[0],
  foreign_sell: foreign[1],
  investment_trust_buy: trust[0],
  investment_trust_sell: trust[1],
  dealer_buy: dealer[0],
  dealer_sell: dealer[1],
});
const margin = (date: string[], margin_balance: Column, short_balance: Column): Data => {
  const none = date.map(() => null);
  return { date, margin_balance, short_balance, margin_buy: none, margin_sell: none, short_sell: none, short_cover: none };
};

/** 2026-12-07（一）～12-18（五），兩週十個交易日。 */
const DATES = ["07", "08", "09", "10", "11", "14", "15", "16", "17", "18"].map((day) => `2026-12-${day}`);

function context(interval: ChipsContext["interval"], { asOf = null, halted = [] }: { asOf?: string | null; halted?: string[] } = {}): ChipsContext {
  const dates = asOf === null ? DATES : DATES.filter((d) => d <= asOf);
  const price = () => Int32Array.from(DATES, (d) => (halted.includes(d) ? MISSING_PRICE : 10_000));
  const columns: BarColumns = {
    n: DATES.length,
    priceScale: 100,
    date: Int32Array.from(DATES, isoToDays),
    open: price(),
    high: price(),
    low: price(),
    close: price(),
    volumeShares: new Float64Array(DATES.length),
    turnoverTwd: new Float64Array(DATES.length),
  };
  const meta = { symbol: "2330", tick_rule: "stock" as const, adjust_events: [], provisional_volume_date: null };
  const visible = { ...columns, n: dates.length };
  return { bars: buildBars(visible, meta, "none", interval), interval, columns, asOf };
}

const rowsOf = (kind: "institutional" | "margin", data: Data, series: ChipsSeries, ctx: ChipsContext) => chipsRows(chipsSource({ kind, data }), series, ctx);

describe("三大法人", () => {
  const data = institutional(
    ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"],
    [[2500, 100, null, 0, 7], [1000, 400, 5, 0, 0]],
    [[0, 200, 1, 0, 1], [300, 0, 1, 0, 0]],
    [[50, 0, 3, 0, 2], [16, 100, 1, 0, 0]],
  );

  it("買賣超＝買進−賣出；合計為三者相加，任一缺值則合計缺值", () => {
    const rows = rowsOf("institutional", data, "total", context("1d"));
    expect(rows.slice(5).map((r) => r.values)).toEqual([
      { foreign: 1500, investment_trust: -300, dealer: 34, total: 1234 },
      { foreign: -300, investment_trust: 200, dealer: -100, total: -200 },
      { foreign: null, investment_trust: 0, dealer: 2, total: null },
      { foreign: 0, investment_trust: 0, dealer: 0, total: 0 },
      { foreign: 7, investment_trust: 1, dealer: 2, total: 10 },
    ]);
    expect(rows[0]?.values).toEqual({ foreign: null, investment_trust: null, dealer: null, total: null });
    expect(rows.every((r) => r.missingDays === 0)).toBe(true);
  });

  it("週 K：加總有值的日子；缺日依所選序列計，停牌日不算缺", () => {
    const total = rowsOf("institutional", data, "total", context("1w")).at(-1);
    expect(total).toEqual({ values: { foreign: 1207, investment_trust: -99, dealer: -62, total: 1044 }, missingDays: 1 });
    expect(rowsOf("institutional", data, "investment_trust", context("1w")).at(-1)?.missingDays).toBe(0);
    expect(rowsOf("institutional", data, "total", context("1w", { halted: ["2026-12-16"] })).at(-1)?.missingDays).toBe(0);
    expect(rowsOf("institutional", data, "total", context("1w"))[0]).toMatchObject({ values: { total: null }, missingDays: 5 });
  });

  it("月 K 只有一根，涵蓋整個月", () => {
    expect(rowsOf("institutional", data, "total", context("1mo"))).toEqual([
      { values: { foreign: 1207, investment_trust: -99, dealer: -62, total: 1044 }, missingDays: 6 },
    ]);
  });
});

describe("融資融券", () => {
  const data = margin(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"], [20_000, 0, 25_000, null], [500, 300, 1000, null]);

  it("券資比＝融券÷融資×100；融資為 0 或任一缺值時缺值", () => {
    const ratios = rowsOf("margin", data, "short_ratio", context("1d")).slice(5).map((r) => r.values.short_ratio);
    expect(ratios).toEqual([2.5, null, 4, null, null]);
  });

  it("週 K 取桶內最後一個有值日", () => {
    expect(rowsOf("margin", data, "margin_balance", context("1w")).at(-1)?.values).toEqual({ margin_balance: 25_000, short_balance: 1000, short_ratio: 4 });
  });

  it("最後一日還沒公布：最後一根標出資料至哪一天，其他根沒有", () => {
    const rows = rowsOf("margin", data, "margin_balance", context("1d"));
    expect(rows.at(-1)?.through).toBe(isoToDays("2026-12-16"));
    expect(rows.slice(0, -1).every((r) => r.through === undefined)).toBe(true);
    const complete = margin(DATES, DATES.map(() => 1), DATES.map(() => 1));
    expect(rowsOf("margin", complete, "margin_balance", context("1d")).at(-1)?.through).toBeUndefined();
  });
});

it("沒有資料：每一根都是缺值", () => {
  const rows = chipsRows(chipsSource({ kind: "margin", data: null }), "margin_balance", context("1d"));
  expect(rows).toHaveLength(10);
  expect(rows.every((r) => Object.values(r.values).every((v) => v === null) && r.through === undefined)).toBe(true);
});

it("重播：重播日之後的籌碼不得進入任何一根，也不得洩漏公布進度", () => {
  const date = "2026-12-15";
  const past = margin(["2026-12-14"], [20_000], [500]);
  const future = margin(["2026-12-14", "2026-12-16", "2026-12-18"], [20_000, 99, 98], [500, 97, 96]);
  for (const interval of ["1d", "1w", "1mo"] as const) {
    const ctx = context(interval, { asOf: date });
    const rows = rowsOf("margin", future, "margin_balance", ctx);
    expect(rows).toEqual(rowsOf("margin", past, "margin_balance", ctx));
    expect(rows.at(-1)?.through).toBe(isoToDays("2026-12-14"));
  }
});

describe("圖例的數字", () => {
  it("股換算張：買賣超帶正負號，餘額不帶；缺值顯示 —", () => {
    expect(chipsText("total", 1_234_000, true)).toBe("+1,234");
    expect(chipsText("dealer", -300_400, true)).toMatch(/^[-−]300$/);
    expect(chipsText("dealer", -400, true)).toBe(chipsText("dealer", 0, true));
    expect(chipsText("margin_balance", 25_480_000, false)).toBe("25,480");
    expect(chipsText("short_ratio", 1.2245, false)).toBe("1.22%");
    expect(chipsText("total", null, true)).toBe("—");
  });
});
