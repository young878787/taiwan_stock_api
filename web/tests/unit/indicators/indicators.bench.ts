/** 正式效能數字：`pnpm -C web exec vitest bench --run indicators`（結尾另列各項中位數）。 */
import { test } from "vitest";

import { catalog, compute } from "../../../src/indicators";
import { MAX_PARAMS, PERF_BARS, syntheticBars } from "./indicators_support";

const bars = syntheticBars(PERF_BARS);
const ids = catalog.indicators.map((s) => s.id);
const variants = [
  { label: "預設參數", paramsOf: () => ({}) },
  { label: "上限參數", paramsOf: (id: string) => MAX_PARAMS[id] ?? {} },
];

for (const { label, paramsOf } of variants) {
  test(`${PERF_BARS} 根，${label}`, async ({ bench }) => {
    const medians: string[] = [];
    const measure = async (name: string, run: () => void) => {
      const result = await bench(`${name}（${label}）`, run).run();
      medians.push(`  ${name}: ${result.latency.p50.toFixed(3)} ms`);
    };
    for (const id of ids) {
      await measure(id, () => {
        compute(id, bars, paramsOf(id));
      });
    }
    await measure(`全部 ${ids.length} 個指標`, () => {
      for (const id of ids) compute(id, bars, paramsOf(id));
    });
    process.stdout.write(`\n${PERF_BARS} 根，${label}，中位數\n${medians.join("\n")}\n`);
  });
}
