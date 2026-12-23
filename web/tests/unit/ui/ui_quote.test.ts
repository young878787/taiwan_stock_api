import { describe, expect, it } from "vitest";

import { isoToDays, type BarColumns } from "../../../src/data/columns";
import { MISSING_PRICE } from "../../../src/data/kbr1";
import { formatPrice, formatSigned, formatVolume, quoteOf } from "../../../src/ui/format/quote";

interface Row {
  date: string;
  close: number | null;
  volume?: number;
}

function columns(rows: Row[]): BarColumns {
  const price = () => Int32Array.from(rows, (r) => (r.close === null ? MISSING_PRICE : Math.round(r.close * 100)));
  return {
    n: rows.length,
    priceScale: 100,
    date: Int32Array.from(rows, (r) => isoToDays(r.date)),
    open: price(),
    high: price(),
    low: price(),
    close: price(),
    volumeShares: Float64Array.from(rows, (r) => r.volume ?? NaN),
    turnoverTwd: Float64Array.from(rows, () => NaN),
  };
}

const meta = (events: { ex_date: string; prev_close: number; ref_price: number }[] = []) => ({
  tick_rule: "stock" as const,
  adjust_events: events.map((e) => ({ ...e, kind: "cash_dividend" as const })),
});

describe("最新行情（漲跌幅以前一交易日收盤計）", () => {
  it("上漲、下跌、平盤", () => {
    const up = quoteOf(columns([{ date: "2026-12-16", close: 100 }, { date: "2026-12-17", close: 101, volume: 2_000_000 }]), meta());
    expect(up).toMatchObject({ date: "2026-12-17", close: 101, base: 100, change: 1, direction: "up", exDividend: false });
    expect(up?.changePct).toBeCloseTo(1, 10);
    expect(quoteOf(columns([{ date: "2026-12-16", close: 100 }, { date: "2026-12-17", close: 99 }]), meta())?.direction).toBe("down");
    expect(quoteOf(columns([{ date: "2026-12-16", close: 100 }, { date: "2026-12-17", close: 100 }]), meta())?.direction).toBe("flat");
  });

  it("除權息日以參考價計，原始價下跌不算虧", () => {
    const bars = columns([{ date: "2026-12-16", close: 100 }, { date: "2026-12-17", close: 96 }]);
    const quote = quoteOf(bars, meta([{ ex_date: "2026-12-17", prev_close: 100, ref_price: 95 }]));
    expect(quote).toMatchObject({ base: 95, change: 1, direction: "up", exDividend: true });
  });

  it("除權息日停牌：復牌首日仍以參考價計", () => {
    const bars = columns([{ date: "2026-12-10", close: 100 }, { date: "2026-12-17", close: 96 }]);
    expect(quoteOf(bars, meta([{ ex_date: "2026-12-15", prev_close: 100, ref_price: 95 }]))?.base).toBe(95);
  });

  it("較早的除權息不影響今天", () => {
    const bars = columns([{ date: "2026-12-16", close: 100 }, { date: "2026-12-17", close: 101 }]);
    expect(quoteOf(bars, meta([{ ex_date: "2026-12-16", prev_close: 110, ref_price: 100 }]))).toMatchObject({ base: 100, exDividend: false });
  });

  it("前一日無成交時往前找最後收盤；當日無成交或沒有前值一律缺值", () => {
    const skipped = columns([{ date: "2026-12-15", close: 100 }, { date: "2026-12-16", close: null }, { date: "2026-12-17", close: 102 }]);
    expect(quoteOf(skipped, meta())?.base).toBe(100);
    const none = quoteOf(columns([{ date: "2026-12-16", close: 100 }, { date: "2026-12-17", close: null }]), meta());
    expect(none).toMatchObject({ close: null, change: null, changePct: null, volumeShares: null, direction: "flat" });
    expect(quoteOf(columns([{ date: "2026-12-17", close: 100 }]), meta())).toMatchObject({ base: null, change: null });
    expect(quoteOf(columns([]), meta())).toBeNull();
  });
});

describe("顯示格式", () => {
  it("價格依升降單位顯示小數", () => {
    expect(formatPrice(9.87, "stock", "2026-12-17")).toBe("9.87");
    expect(formatPrice(35.5, "stock", "2026-12-17")).toBe("35.50");
    expect(formatPrice(98, "stock", "2026-12-17")).toBe("98.0");
    expect(formatPrice(235, "stock", "2026-12-17")).toBe("235.0");
    expect(formatPrice(1085, "stock", "2026-12-17")).toBe("1,085");
    expect(formatPrice(35.5, "etf", "2026-12-17")).toBe("35.50");
    expect(formatPrice(98, "etf", "2026-12-17")).toBe("98.00");
  });

  it("不在檔位上的價格（參考價、舊資料）不得四捨五入掉", () => {
    expect(formatPrice(998.75, "stock", "2026-12-17")).toBe("998.75");
  });

  it("漲跌帶正負號，小數不少於兩個比較價中較細者", () => {
    expect(formatSigned(0.05, "stock", "2026-12-17", [50, 49.95])).toBe("+0.05");
    expect(formatSigned(-5, "stock", "2026-12-17", [1080, 1085])).toBe("-5");
    expect(formatSigned(0, "stock", "2026-12-17", [100, 100])).toBe("0.0");
  });

  it("成交量以張；不足 1 張顯示股；缺值為 —", () => {
    expect(formatVolume(12_345_678)).toBe("12,346 張");
    expect(formatVolume(1000)).toBe("1 張");
    expect(formatVolume(999)).toBe("999 股");
    expect(formatVolume(0)).toBe("0 股");
    // OBV 會是負的
    expect(formatVolume(-12_345_678)).toBe("-12,346 張");
    expect(formatVolume(null)).toBe("—");
    expect(formatVolume(NaN)).toBe("—");
    expect(formatPrice(null, "stock", "2026-12-17")).toBe("—");
  });
});
