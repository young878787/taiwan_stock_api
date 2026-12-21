import { describe, expect, it } from "vitest";

import { catalog, compute, defaultParams, type IndicatorBars, IndicatorInputError } from "../../../src/indicators";
import { MAX_PARAMS, syntheticBars } from "./indicators_support";

const bars = syntheticBars(700);

function truncate(source: typeof bars, length: number): typeof bars {
  return {
    open: source.open.slice(0, length),
    high: source.high.slice(0, length),
    low: source.low.slice(0, length),
    close: source.close.slice(0, length),
    volume_shares: source.volume_shares.slice(0, length),
  };
}

describe("無前視：截尾後，前段輸出不變", () => {
  const variants = catalog.indicators.flatMap((spec) => [
    { id: spec.id, label: "預設參數", params: defaultParams(spec.id) },
    { id: spec.id, label: "上限參數", params: MAX_PARAMS[spec.id] ?? {} },
  ]);

  it.each(variants)("$id（$label）", ({ id, params }) => {
    const full = compute(id, bars, params);
    for (const length of [0, 1, 2, 9, 14, 20, 26, 34, 199, 500, 699]) {
      const part = compute(id, truncate(bars, length), params);
      for (const [name, values] of Object.entries(full)) {
        expect(part[name], `${name}@${length}`).toEqual(values.slice(0, length));
      }
    }
  });
});

describe("輸入", () => {
  const plain = {
    open: Array.from(bars.open),
    high: Array.from(bars.high),
    low: Array.from(bars.low),
    close: Array.from(bars.close),
    volume_shares: Array.from(bars.volume_shares),
  };

  it("number[] 與 Float64Array 結果相同，且不修改輸入", () => {
    const before = structuredClone(plain);
    for (const spec of catalog.indicators) {
      expect(compute(spec.id, plain)).toEqual(compute(spec.id, bars));
    }
    expect(plain).toEqual(before);
  });

  it.each([
    ["NaN", Number.NaN],
    ["null", null],
    ["undefined", undefined],
    ["Infinity", Number.POSITIVE_INFINITY],
    ["字串", "101"],
  ])("缺值或非有限值（%s）要報錯並指出欄位與索引", (_label, bad) => {
    const close = plain.close.slice(0, 40);
    close[7] = bad as number;
    const run = () => compute("sma", { close });
    expect(run).toThrow(IndicatorInputError);
    expect(run).toThrow(expect.objectContaining({ column: "close", index: 7 }));
  });

  it("長度不足暖機根數時仍要檢查缺值", () => {
    expect(() => compute("sma", { close: [1, Number.NaN] })).toThrow(IndicatorInputError);
  });

  it.each([
    ["sma", { open: [1] }, "close"],
    ["kd", { high: [1], close: [1] }, "low"],
    ["vol_ma", { close: [1] }, "volume_shares"],
  ] satisfies [string, IndicatorBars, string][])("%s 缺欄位時報錯", (id, input, column) => {
    expect(() => compute(id, input)).toThrow(expect.objectContaining({ column, index: null }));
  });

  it("多欄位指標的長度必須一致", () => {
    expect(() => compute("kd", { high: [1, 2], low: [1, 2], close: [1] })).toThrow(IndicatorInputError);
  });

  it("只檢查指標用到的欄位", () => {
    expect(() => compute("sma", { close: [1, 2], high: [Number.NaN] }, { n: 1 })).not.toThrow();
  });

  it("source 參數決定讀哪一欄", () => {
    const out = compute("sma", { high: [3, 5], close: [1, 1] }, { n: 2, source: "high" });
    expect(out.value?.[1]).toBe(4);
  });
});
