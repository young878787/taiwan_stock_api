/**
 * 效能守門：5,000 根重算。門檻放寬為 16 ms 預算的 5 倍，避免負載波動造成誤判；
 * 正式數字以 `pnpm -C web exec vitest bench --run indicators` 為準。
 */
import { describe, expect, it } from "vitest";

import { catalog, compute } from "../../../src/indicators";
import { MAX_PARAMS, PERF_BARS, syntheticBars } from "./indicators_support";

const LIMIT_MS = 16 * 5;
const bars = syntheticBars(PERF_BARS);

function medianMs(run: () => void): number {
  for (let i = 0; i < 5; i++) run();
  const samples = Array.from({ length: 15 }, () => {
    const start = performance.now();
    run();
    return performance.now() - start;
  }).sort((a, b) => a - b);
  return samples[7] as number;
}

describe(`${PERF_BARS} 根重算`, () => {
  it.each(catalog.indicators.flatMap((s) => [[s.id, "預設參數", {}], [s.id, "上限參數", MAX_PARAMS[s.id]]] as const))(
    "%s（%s）中位數低於放寬門檻",
    (id, _label, params) => {
      expect(medianMs(() => compute(id, bars, params))).toBeLessThan(LIMIT_MS);
    },
  );
});
