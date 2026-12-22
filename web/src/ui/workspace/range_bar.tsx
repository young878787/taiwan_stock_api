/** 圖表下緣：顯示區間、復權、價格座標。長區間改用週 K、月 K，才放得進一個畫面。 */
import type { Layout } from "../../data";
import { Segmented } from "../common/segmented";
import { ADJUSTS } from "../format/labels";
import type { Services } from "../services";
import { RANGES } from "../state/ranges";

const SCALES = [
  ["linear", "線性"],
  ["log", "對數"],
  ["percent", "%"],
] as const;

export function RangeBar({ services }: { services: Services }) {
  const { chart } = services;
  const layout = services.layouts.current.value;
  const ready = chart.load.value.kind === "ready" && chart.port.value !== null;
  const patch = (changes: Partial<Layout>) => services.patchLayout(changes);
  return (
    <div class="range-bar">
      <div class="ranges" role="group" aria-label="顯示區間">
        {RANGES.map((range) => (
          <button
            key={range.name}
            type="button"
            title={range.interval === "1d" ? undefined : `以${range.interval === "1w" ? "週" : "月"} K 顯示`}
            disabled={!ready}
            onClick={() => services.showRange(range)}
          >
            {range.name}
          </button>
        ))}
      </div>
      <span class="spacer" />
      <Segmented label="復權" options={ADJUSTS} value={layout?.adjust} onChange={(adjust) => patch({ adjust })} />
      <Segmented label="價格座標" options={SCALES} value={layout?.price_scale ?? "linear"} onChange={(price_scale) => patch({ price_scale })} />
    </div>
  );
}
