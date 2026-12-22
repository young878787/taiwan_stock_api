import { describe, expect, it } from "vitest";

import { linePath, monthEnds, niceTicks } from "../../../src/backtest/equity";
import { METRICS, percent, percentagePoints, rate, twd } from "../../../src/backtest/format";
import { RESULT } from "./backtest_support";

describe("數值一律帶單位", () => {
  it("百分比、百分點、費率、金額", () => {
    expect(percent(0.12346, true)).toBe("+12.35%");
    expect(percent(-0.05, true)).toBe("-5.00%");
    expect(percent(0.2)).toBe("20.00%");
    expect(percent(null)).toBe("—");
    expect(percentagePoints(0.025)).toBe("+2.50 個百分點");
    expect(percentagePoints(null)).toBe("—");
    expect(rate(0.001425)).toBe("0.1425%");
    expect(twd(1_100_000.4)).toBe("1,100,000 元");
  });

  it("每個指標都有定義文字，勿把勝率講成逐筆勝率", () => {
    expect(METRICS.every((m) => m.definition.length > 0)).toBe(true);
    const byKey = Object.fromEntries(METRICS.map((m) => [m.key, m]));
    expect(byKey.win_rate?.definition).toContain("不是逐筆");
    expect(byKey.annual_return?.definition).toContain("252");
    expect(byKey.max_drawdown?.format(0.2)).toBe("20.00%");
    expect(byKey.trade_count?.format(4)).toBe("4 次");
    expect(byKey.sharpe?.format(0.5)).toBe("0.50");
    expect(byKey.win_rate?.format(null)).toBe("—");
  });
});

describe("淨值曲線", () => {
  it("刻度為整齊的數字並涵蓋範圍", () => {
    const ticks = niceTicks(0.93, 1.37, 4);
    expect(ticks[0]).toBeLessThanOrEqual(0.93);
    expect(ticks[ticks.length - 1]).toBeGreaterThanOrEqual(1.37);
    expect(ticks).toEqual([0.8, 1, 1.2, 1.4]);
    expect(niceTicks(1, 1, 4).length).toBeGreaterThan(1);
  });

  it("缺值處斷線，不補成直線", () => {
    const path = linePath([1, 2, null, 4, 5], (i) => i * 10, (v) => v);
    expect(path).toBe("M0 1L10 2M30 4L40 5");
    expect(linePath([null, null], (i) => i, (v) => v)).toBe("");
  });

  it("資料表取每月最後一個交易日", () => {
    expect(monthEnds(["2024-01-02", "2024-01-31", "2024-02-01", "2024-02-02"])).toEqual([1, 3]);
    expect(monthEnds(RESULT.equity.date)).toEqual([4]);
  });
});
