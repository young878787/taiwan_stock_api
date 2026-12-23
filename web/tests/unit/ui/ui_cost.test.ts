import { describe, expect, it } from "vitest";

import { summarizePosition } from "../../../src/chart/model/drawing/position";
import { estimateNet } from "../../../src/ui/format/cost";

describe("部位規劃的含稅費估算（contracts/cost_schedule.json）", () => {
  it("多單股票：買賣各收手續費，賣出收 0.3% 證交稅", () => {
    const net = estimateNet(summarizePosition("long", 100, 110, 95, 1), "stock", "2026-12-22");
    // 目標：手續費 142.5 + 156.75、稅 330 → 成本 629.25；停損：142.5 + 135.375、稅 285 → 562.875
    expect(net).toMatchObject({ commissionRate: 0.001425, taxRate: 0.003, pending: false });
    expect(net?.reward).toBeCloseTo(10_000 - 629.25, 6);
    expect(net?.risk).toBeCloseTo(5_000 + 562.875, 6);
    expect(net?.riskReward).toBeCloseTo((10_000 - 629.25) / (5_000 + 562.875), 10);
  });

  it("空單：證交稅收在賣出的進場端", () => {
    const net = estimateNet(summarizePosition("short", 100, 90, 105, 1), "etf", "2026-12-22");
    expect(net?.taxRate).toBe(0.001);
    expect(net?.reward).toBeCloseTo(10_000 - (142.5 + 100 + 128.25), 6);
  });

  it("手續費每邊最低 20 元", () => {
    const net = estimateNet(summarizePosition("long", 5, 6, 4, 1), "stock", "2026-12-22");
    expect(net?.reward).toBeCloseTo(1000 - (20 + 20 + 18), 6);
  });

  it("依日期查表；未完成立法的區段要標示", () => {
    const bond = (date: string) => estimateNet(summarizePosition("long", 30, 31, 29, 1), "bond_etf", date);
    expect(bond("2036-12-31")).toMatchObject({ taxRate: 0, pending: false });
    expect(bond("2037-01-01")).toMatchObject({ taxRate: 0.001, pending: true });
  });

  it("方向錯誤的部位不給淨風報比；扣完成本沒有賺頭也不給", () => {
    expect(estimateNet(summarizePosition("long", 100, 110, 105, 1), "stock", "2026-12-22")?.riskReward).toBeNull();
    expect(estimateNet(summarizePosition("long", 100, 100.5, 95, 1), "stock", "2026-12-22")?.riskReward).toBeNull();
  });
});
