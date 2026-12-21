import { describe, expect, it } from "vitest";

import { catalog, compute, warmup } from "../../../src/indicators";
import { goldenCases } from "./indicators_support";

const TOLERANCE = catalog.tolerance.abs_or_rel;

/** 回傳不符合黃金樣本的位置；null 必須對 NaN，數值須在 1e-9 × max(1, |expected|) 內。 */
function mismatches(actual: Float64Array, expected: (number | null)[]): string[] {
  if (actual.length !== expected.length) return [`長度 ${actual.length} ≠ ${expected.length}`];
  return expected.flatMap((want, i) => {
    const got = actual[i] as number;
    const ok =
      want === null ? Number.isNaN(got) : Math.abs(got - want) <= TOLERANCE * Math.max(1, Math.abs(want));
    return ok ? [] : [`[${i}] 得到 ${got}，期望 ${want}`];
  });
}

const cases = goldenCases();

describe("黃金樣本", () => {
  it("涵蓋 3 個案例與目錄內全部指標", () => {
    expect(cases.map((c) => c.case)).toEqual(["flat_then_rise_30", "short_5", "synthetic_120"]);
    for (const c of cases) {
      expect(new Set(c.results.map((r) => r.indicator))).toEqual(new Set(catalog.indicators.map((s) => s.id)));
    }
  });

  describe.each(cases)("$case", (golden) => {
    it.each(golden.results.map((r) => ({ ...r, label: `${r.indicator} ${JSON.stringify(r.params)}` })))(
      "$label",
      ({ indicator, params, outputs }) => {
        const actual = compute(indicator, golden.bars, params);
        expect(Object.keys(actual)).toEqual(Object.keys(outputs));
        for (const [name, expected] of Object.entries(outputs)) {
          expect(mismatches(actual[name] as Float64Array, expected), name).toEqual([]);
        }
      },
    );

    it("第一個非 NaN 的索引等於 warmup()，長度不足時整段 NaN", () => {
      for (const { indicator, params } of golden.results) {
        const actual = compute(indicator, golden.bars, params);
        for (const [name, start] of Object.entries(warmup(indicator, params))) {
          const first = (actual[name] as Float64Array).findIndex((v) => !Number.isNaN(v));
          expect(first, `${indicator}.${name}`).toBe(start < golden.bars.close.length ? start : -1);
        }
      }
    });
  });
});
