import { describe, expect, it } from "vitest";

import { positionLabels, summarizePosition } from "../../../src/chart/model/drawing/position";
import { snapToTick, tickSize } from "../../../src/chart/model/ticks";

describe("升降單位（tw-market-quant §3）", () => {
  const date = "2026-12-22";

  it("股票六級距", () => {
    const table: [number, number][] = [
      [9.99, 0.01],
      [10, 0.05],
      [49.95, 0.05],
      [50, 0.1],
      [100, 0.5],
      [500, 1],
      [999, 1],
      [1000, 5],
    ];
    for (const [price, tick] of table) expect(tickSize(price, "stock", date), `${price}`).toBe(tick);
  });

  it("ETF 二級距", () => {
    expect(tickSize(49.99, "etf", date)).toBe(0.01);
    expect(tickSize(50, "etf", date)).toBe(0.05);
    expect(tickSize(1500, "etf", date)).toBe(0.05);
  });

  it("2027-07-05 起千元以上股票為 1 元", () => {
    expect(tickSize(1500, "stock", "2027-07-02")).toBe(5);
    expect(tickSize(1500, "stock", "2027-07-05")).toBe(1);
    expect(tickSize(999, "stock", "2027-07-05")).toBe(1);
    expect(tickSize(1500, "etf", "2027-07-05")).toBe(0.05);
  });

  it("吸附到最接近的檔位且沒有浮點雜訊", () => {
    expect(snapToTick(101.23, "stock", date)).toBe(101);
    expect(snapToTick(101.26, "stock", date)).toBe(101.5);
    expect(snapToTick(10.02, "stock", date)).toBe(10);
    expect(snapToTick(33.333, "stock", date)).toBe(33.35);
    expect(snapToTick(1102.4, "stock", date)).toBe(1100);
    expect(snapToTick(0.001, "stock", date)).toBe(0.01);
    expect(snapToTick(21.567, "etf", date)).toBe(21.57);
  });
});

describe("部位試算", () => {
  it("多單：風報比、張數與金額（未含成本）", () => {
    const s = summarizePosition("long", 1105, 1200, 1060, 2);
    expect(s).toMatchObject({ shares: 2000, amountTwd: 2_210_000, riskTwd: 90_000, rewardTwd: 190_000, problem: null });
    expect(s.riskReward).toBeCloseTo(95 / 45, 12);
    const labels = positionLabels(s);
    expect(labels.entry).toContain("2 張");
    expect(labels.entry).toContain("2,210,000");
    expect(labels.ratio).toContain("2.11");
    expect(labels.ratio).toContain("未含成本");
  });

  it("空單方向相反；零股以小數張", () => {
    const s = summarizePosition("short", 50, 45, 52, 0.5);
    expect(s).toMatchObject({ shares: 500, amountTwd: 25_000, riskTwd: 1000, rewardTwd: 2500, riskReward: 2.5 });
  });

  it("停損或目標方向錯誤時不給風報比並說明", () => {
    expect(summarizePosition("long", 100, 110, 101, 1)).toMatchObject({ riskReward: null, problem: "停損需低於進場價" });
    expect(summarizePosition("long", 100, 99, 90, 1).problem).toBe("目標需高於進場價");
    expect(summarizePosition("short", 100, 90, 95, 1).problem).toBe("停損需高於進場價");
    expect(summarizePosition("long", 100, 110, 100, 1).riskReward).toBeNull();
    expect(positionLabels(summarizePosition("long", 100, 110, 101, 1)).ratio).toContain("停損需低於進場價");
  });
});
