import { describe, expect, it } from "vitest";

import { barChange } from "../../../src/chart/model/change";
import type { ChartBar } from "../../../src/chart/port";

const bar = (date: string, close: number): ChartBar =>
  ({ date, firstDate: date, open: close, high: close, low: close, close, volumeShares: 0, turnoverTwd: 0, provisional: false }) as ChartBar;
const dividend = { ex_date: "2026-12-17", prev_close: 100, ref_price: 95 };

describe("K 棒漲跌", () => {
  it("以前一根收盤為準；第一根沒有基準", () => {
    const bars = [bar("2026-12-16", 100), bar("2026-12-17", 101)];
    expect(barChange(bars, 0, "none", [])).toEqual({ base: null, change: null, changePct: null, exDividend: false });
    expect(barChange(bars, 1, "none", [])).toMatchObject({ base: 100, change: 1, exDividend: false });
  });

  it("除權息當根以參考價為準：原始價下跌但其實上漲", () => {
    const bars = [bar("2026-12-16", 100), bar("2026-12-17", 96)];
    expect(barChange(bars, 1, "none", [dividend])).toMatchObject({ base: 95, change: 1, exDividend: true });
  });

  it("前復權的前一根已換算，不再調整", () => {
    const bars = [bar("2026-12-16", 95), bar("2026-12-17", 96)];
    expect(barChange(bars, 1, "forward", [dividend])).toMatchObject({ base: 95, change: 1, exDividend: false });
  });

  it("週 K 內有除權息：前一週收盤乘上事件比值", () => {
    const bars = [bar("2026-12-11", 110), bar("2026-12-18", 104.5)];
    expect(barChange(bars, 1, "none", [dividend])).toMatchObject({ base: 104.5, change: 0, exDividend: true });
  });
});
