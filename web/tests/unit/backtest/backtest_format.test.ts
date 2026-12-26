import { describe, expect, it } from "vitest";

import { definition, EXIT_LABELS, percent, percentagePoints, price, rate, shortTwd, tone, twd } from "../../../src/backtest/format";
import { areaPath, barPath, linePath, monthEnds, niceTicks, yearStarts } from "../../../src/backtest/result/axis";
import { heat } from "../../../src/backtest/result/MonthlyHeatmap";
import { CATALOG, contract } from "./backtest_support";

describe("數值一律帶單位", () => {
  it("百分比、百分點、費率、金額", () => {
    expect(percent(0.12346, true)).toBe("+12.35%");
    expect(percent(-0.05, true)).toBe("-5.00%");
    expect(percent(-0.00001, true)).toBe("0.00%");
    expect(percent(12.3456)).toBe("1,234.56%");
    expect(percent(0.256, false, 0)).toBe("26%");
    expect(percent(null)).toBe("—");
    expect(percentagePoints(0.025)).toBe("+2.50 個百分點");
    expect(percentagePoints(null)).toBe("—");
    expect(rate(0.001425)).toBe("0.1425%");
    expect(twd(1_100_000.4)).toBe("1,100,000 元");
    expect(twd(-0.3, true)).toBe("0 元");
    expect(twd(1200, true)).toBe("+1,200 元");
    expect(price(142.0711)).toBe("142.0711");
    expect(price(1500)).toBe("1,500.00");
  });

  it("契約裡每一種賣出原因都有名稱，而且不重複", () => {
    const reasons = JSON.stringify(contract<unknown>("api/backtest_result.schema.json"));
    for (const [reason, label] of Object.entries(EXIT_LABELS)) expect(reasons, label).toContain(`"${reason}"`);
    for (const block of CATALOG.blocks.filter((b) => b.kind === "exit" && b.id !== "signal_off")) expect(EXIT_LABELS, block.id).toHaveProperty(block.id);
    expect(new Set(Object.values(EXIT_LABELS)).size).toBe(Object.keys(EXIT_LABELS).length);
  });

  it("座標軸的短金額", () => {
    expect([0, 9000, 12_000_000, 1.5e8, -2.5e6].map(shortTwd)).toEqual(["0 元", "9,000 元", "1,200 萬", "1.5 億", "-250 萬"]);
  });

  it("漲紅跌綠；零與缺值不上色", () => {
    expect([tone(1), tone(-1), tone(0), tone(null)]).toEqual(["bt-up", "bt-down", "", ""]);
  });

  it("定義取自積木目錄", () => {
    expect(definition(CATALOG, "win_rate")).toContain("扣成本");
    expect(definition(CATALOG, "沒有的指標")).toBe("");
  });
});

describe("座標計算", () => {
  it("刻度整齊、涵蓋範圍，沒有 -0", () => {
    expect(niceTicks(0.93, 1.31, 4)).toEqual([0.9, 1, 1.1, 1.2, 1.3, 1.4]);
    expect(niceTicks(9_800_000, 24_000_000, 4)).toEqual([5e6, 1e7, 1.5e7, 2e7, 2.5e7]);
    expect(niceTicks(-0.23, 0, 2).some((v) => Object.is(v, -0))).toBe(false);
    const flat = niceTicks(1e6, 1e6, 4);
    expect((flat[0] as number) < 1e6 && (flat.at(-1) as number) > 1e6).toBe(true);
  });

  it("缺值斷開；區塊封閉到基準線", () => {
    const [x, y] = [(i: number) => i * 10, (v: number) => 100 - v];
    expect(linePath([1, 2, null, 4], x, y)).toBe("M0 99L10 98M30 96");
    expect(areaPath([1, 2], x, y, 0)).toBe("M0 99L10 98L10 100L0 100Z");
    expect(areaPath([], x, y, 0)).toBe("");
  });

  it("長條貼著基準線；很矮時圓角不超過高度", () => {
    expect(barPath(0, 20, 100, 60)).toBe("M0 100L0 64Q0 60 4 60L16 60Q20 60 20 64L20 100Z");
    expect(barPath(0, 20, 100, 140)).toContain("L0 136Q0 140 4 140");
    expect(barPath(0, 20, 100, 99)).toContain("L0 100Q0 99 1 99");
  });

  it("月底、橫軸年份", () => {
    expect(monthEnds(["2024-01-02", "2024-01-31", "2024-02-01"])).toEqual([1, 2]);
    const dates = Array.from({ length: 10 }, (_, year) => [`${2010 + year}-01-04`, `${2010 + year}-07-01`]).flat();
    expect(yearStarts(dates, 2000).map((l) => l.label)).toEqual(["2011", "2012", "2013", "2014", "2015", "2016", "2017", "2018", "2019"]);
    const narrow = yearStarts(dates, 200);
    expect(narrow.length).toBeLessThanOrEqual(5);
    expect(yearStarts(["2024-01-02", "2024-01-03"], 500).map((l) => l.anchor)).toEqual(["start", "end"]);
  });

  it("月報酬的色階：零附近不上色、正負對稱", () => {
    expect([0, 0.0001, 0.01, 0.02, 0.07, 0.3, -0.01, -0.3, null].map(heat)).toEqual([0, 0, 1, 2, 3, 4, -1, -4, 0]);
  });
});
