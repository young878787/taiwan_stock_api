import { describe, expect, it } from "vitest";

import { figuresOf, indicatorRows, type RowBar } from "../../../src/chart/model/indicator_rows";
import { catalog, compute, defaultParams } from "../../../src/indicators";

const bars: RowBar[] = Array.from({ length: 60 }, (_, i) => {
  const close = 100 + Math.sin(i / 3) * 5 + i * 0.2;
  return { open: close - 0.5, high: close + 1, low: close - 1.5, close, volume: (i + 1) * 1500 };
});
const columns = {
  open: bars.map((b) => b.open),
  high: bars.map((b) => b.high),
  low: bars.map((b) => b.low),
  close: bars.map((b) => b.close),
  volume_shares: bars.map((b) => b.volume as number),
};

describe("指標列（值一律由 web/src/indicators 計算）", () => {
  for (const spec of catalog.indicators) {
    it(`${spec.id}：與 compute 相同，暖機期留空`, () => {
      const rows = indicatorRows(spec.id, defaultParams(spec.id), bars);
      const expected = compute(spec.id, columns, defaultParams(spec.id));
      const scale = ["vol_ma", "obv"].includes(spec.id) ? 1000 : 1;
      expect(rows).toHaveLength(bars.length);
      for (const { name } of spec.outputs) {
        rows.forEach((row, i) => {
          const value = expected[name]?.[i] as number;
          if (Number.isNaN(value)) {
            expect(row[name]).toBeUndefined();
            expect(row.values[name]).toBeNull();
          } else {
            expect(row[name]).toBeCloseTo(value / scale, 9);
            expect(row.values[name]).toBe(value);
          }
        });
      }
      // 每個輸出欄都有對應的圖形
      const keys = figuresOf(spec.id).map((f) => f.key);
      for (const { name } of spec.outputs) expect(keys).toContain(name);
    });
  }

  it("vol_ma 另畫量柱：股數換算張顯示", () => {
    const rows = indicatorRows("vol_ma", defaultParams("vol_ma"), bars);
    expect(rows[3]?.volume).toBe(6);
    expect(rows[3]?.up).toBe(true);
    expect(figuresOf("vol_ma")[0]).toMatchObject({ key: "volume", type: "bar" });
    expect(figuresOf("macd").find((f) => f.key === "hist")?.type).toBe("bar");
  });

  it("輸入含缺值時報錯而不是靜默算下去", () => {
    const broken = bars.map((b, i) => (i === 5 ? { ...b, volume: undefined } : b));
    expect(() => indicatorRows("vol_ma", defaultParams("vol_ma"), broken)).toThrow(/volume_shares/);
    expect(indicatorRows("sma", defaultParams("sma"), broken)).toHaveLength(bars.length);
  });
});
