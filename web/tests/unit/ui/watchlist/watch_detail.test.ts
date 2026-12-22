import { describe, expect, it } from "vitest";

import { daysToIso, isoToDays, type BarColumns, type SymbolMeta } from "../../../../src/data";
import { capDate, capUsable, chipsRange, detailOf, formatCap, institutionalFlows, marginFlows } from "../../../../src/ui/watchlist/detail";

/** 每天一根（含週末，日期好算）：收盤 = 100 + i，高低各 ±1，量 1000 股。 */
function bars(first: string, n: number): BarColumns {
  const at = (offset: number) => Int32Array.from({ length: n }, (_, i) => (100 + i + offset) * 100);
  return {
    n, priceScale: 100, date: Int32Array.from({ length: n }, (_, i) => isoToDays(first) + i),
    open: at(0), high: at(1), low: at(-1), close: at(0),
    volumeShares: Float64Array.from({ length: n }, (_, i) => (i === n - 1 ? 3000 : 1000)), turnoverTwd: new Float64Array(n),
  };
}
const meta = (adjust_events: SymbolMeta["adjust_events"] = []) => ({ tick_rule: "stock" as const, provisional_volume_date: null, adjust_events });
const cash = (ex_date: string, prev_close: number, ref_price: number) => ({ ex_date, prev_close, ref_price, kind: "cash_dividend" as const });

describe("詳情", () => {
  it("量比、當日區間、52 週區間", () => {
    const columns = bars("2025-01-01", 500);
    const detail = detailOf({ columns, meta: meta() }, null);
    expect(detail?.volumeRatio).toBe(3);
    expect(detail?.day).toEqual({ low: 598, high: 600, close: 599, position: 0.5 });
    // 52 週＝364 天：最早一根是 499 − 364 = 135
    expect(detail?.year?.low).toBe(234);
    expect(detail?.year?.high).toBe(600);
    expect(detail?.yearSince).toBeNull();
  });

  it("52 週區間以前復權計：除息前的低點乘上因子", () => {
    const columns = bars("2026-01-01", 10);
    const detail = detailOf({ columns, meta: meta([cash("2026-01-06", 104, 52)]) }, null);
    expect(detail?.year?.low).toBe(49.5);
    expect(detail?.day?.low).toBe(108);
    expect(detail?.yearSince).toBe("2026-01-01");
  });

  it("截止日：之後的 K 棒與除權息事件都不影響結果", () => {
    const columns = bars("2025-01-01", 500);
    const asOf = "2026-03-01";
    const n = isoToDays(asOf) - isoToDays("2025-01-01") + 1;
    const cut = detailOf({ columns, meta: meta([cash("2026-03-02", 100, 50)]) }, asOf);
    expect(cut?.quote.date).toBe(asOf);
    expect(cut?.year?.high).toBe(100 + n);
    expect(cut).toEqual(detailOf({ columns: { ...bars("2025-01-01", n), volumeShares: columns.volumeShares.subarray(0, n) }, meta: meta() }, null));
    expect(detailOf({ columns, meta: meta() }, "2020-01-01")).toBeNull();
  });

  it("當日無成交：區間為缺值，不報錯", () => {
    const columns = bars("2026-01-01", 3);
    for (const name of ["open", "high", "low", "close"] as const) columns[name][2] = -2147483648;
    const detail = detailOf({ columns, meta: meta() }, null);
    expect(detail).toMatchObject({ day: null, year: null, volumeRatio: null });
  });
});

describe("籌碼", () => {
  const date = Array.from({ length: 8 }, (_, i) => daysToIso(isoToDays("2026-12-10") + i));
  const institutional = {
    date,
    foreign_buy: date.map((_, i) => 1000 * i), foreign_sell: date.map(() => 2000),
    investment_trust_buy: date.map(() => 500), investment_trust_sell: date.map(() => 0),
    dealer_buy: date.map((_, i) => (i === 7 ? null : 0)), dealer_sell: date.map(() => 100),
  };

  it("買賣超＝買－賣，取近 5 日；任一法人缺值時合計為缺值", () => {
    const table = institutionalFlows(institutional, null);
    expect(table.date).toBe("2026-12-17");
    expect(table.rows.map((r) => [r.name, r.days.at(-1)?.value])).toEqual([["外資", 5000], ["投信", 500], ["自營商", null], ["合計", null]]);
    expect(table.rows[0]?.days.map((d) => d.value)).toEqual([1000, 2000, 3000, 4000, 5000]);
    expect(table.rows[3]?.days[3]).toEqual({ date: "2026-12-16", value: 4400 });
  });

  it("截止日之後的籌碼不顯示；沒有資料時日期為 null", () => {
    expect(institutionalFlows(institutional, "2026-12-12").rows[0]?.days).toHaveLength(3);
    expect(institutionalFlows(institutional, "2026-12-12").date).toBe("2026-12-12");
    expect(institutionalFlows(null, null)).toMatchObject({ date: null, rows: [{ days: [] }, {}, {}, {}] });
    expect(marginFlows(null, null)).toMatchObject({ date: null, rows: [{ balance: null, days: [] }, { balance: null }] });
  });

  it("融資融券：餘額與較前一筆的增減", () => {
    const flat = date.map(() => 0);
    const margin = {
      date, margin_balance: date.map((_, i) => 1000 * i * i), margin_buy: flat, margin_sell: flat,
      short_balance: date.map((_, i) => (i === 6 ? null : 5000)), short_sell: flat, short_cover: flat,
    };
    const table = marginFlows(margin, null);
    expect(table.rows[0]).toMatchObject({ balance: 49_000 });
    expect(table.rows[0]?.days.map((d) => d.value)).toEqual([5000, 7000, 9000, 11_000, 13_000]);
    expect(table.rows[1]?.days.map((d) => d.value)).toEqual([0, 0, 0, null, null]);
    expect(marginFlows(margin, date[0] as string).rows[0]).toMatchObject({ balance: 0, days: [] });
  });
});

it("查詢範圍：平常往前 30 天；重播一次取整年，市值取當月 1 日", () => {
  expect(chipsRange("2026-12-18", null)).toEqual({ start: "2026-11-18" });
  expect(chipsRange("2026-12-18", "2020-03-05")).toEqual({ start: "2019-12-02", end: "2020-12-31" });
  expect(capDate("2020-03-05")).toBe("2020-03-01");
  expect(capDate(null)).toBeNull();
});

it("市值單位", () => {
  expect([28_134_000_000_000, 320_400_000_000, 870_000_000].map(formatCap)).toEqual(["28.13 兆", "3,204 億", "8.7 億"]);
});

it("市值快照：過舊（資料沒補齊）或晚於重播日都不能用", () => {
  expect(capUsable("2010-03-31", "2026-12-17", null)).toBe(false);
  expect(capUsable("2026-11-30", "2026-12-17", null)).toBe(true);
  expect(capUsable("2020-01-31", "2026-12-17", "2020-03-31")).toBe(true);
  expect(capUsable("2020-04-01", "2026-12-17", "2020-03-31")).toBe(false);
});
