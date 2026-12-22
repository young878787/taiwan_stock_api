/** 圖表下緣：顯示區間、跳到日期、復權、價格座標。長區間改用週 K、月 K，才放得進一個畫面。 */
import { CalendarSearch } from "lucide-preact";

import type { Layout } from "../../data";
import { ICON, IconButton } from "../common/icon_button";
import { Segmented } from "../common/segmented";
import { ADJUSTS } from "../format/labels";
import { useViewState } from "../nav/use_view";
import type { Services } from "../services";
import { RANGES } from "../state/ranges";

const SCALES = [
  ["linear", "線性", "線性座標"],
  ["log", "對數", "對數座標（Alt+L）"],
  ["percent", "%", "百分比座標（Alt+P）"],
] as const;

/** 價格座標與價格軸的切換鈕。比較時各檔只有百分比可比，線性與對數停用。 */
function ScaleControls({ services, ready }: { services: Services; ready: boolean }) {
  const layout = services.layouts.current.value;
  const view = useViewState(services);
  const port = services.chart.port.value;
  const comparing = (layout?.compare?.length ?? 0) > 0;
  const auto = view?.autoScale ?? null;
  return (
    <>
      <div class="segmented" role="group" aria-label="價格座標">
        {SCALES.map(([scale, text, hint]) => (
          <button
            key={scale}
            type="button"
            title={comparing && scale !== "percent" ? "比較時只能用百分比座標" : hint}
            aria-pressed={(layout?.price_scale ?? "linear") === scale}
            disabled={comparing && scale !== "percent"}
            onClick={() => services.patchLayout({ price_scale: scale })}
          >
            {text}
          </button>
        ))}
      </div>
      <span class="divider" />
      <div class="segmented" role="group" aria-label="價格軸">
        <button
          type="button"
          title="自動縮放：畫面內的最高與最低都看得到"
          // 函式庫查不到狀態時當成單純的動作鈕
          aria-pressed={auto ?? undefined}
          disabled={!ready}
          onClick={() => port?.setAutoScale(true)}
        >
          {auto === null && ready ? "自動縮放" : "自動"}
        </button>
        <button
          type="button"
          title="價格軸上下顛倒（Alt+I）"
          aria-pressed={layout?.invert_scale ?? false}
          onClick={() => services.patchLayout({ invert_scale: !(layout?.invert_scale ?? false) })}
        >
          反轉
        </button>
      </div>
    </>
  );
}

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
        <IconButton label="跳到日期" hint="跳到日期（Alt+G）" class="nav-goto-button" disabled={!ready} onClick={() => (services.dialog.value = { kind: "goto" })}>
          <CalendarSearch {...ICON} size={16} />
        </IconButton>
      </div>
      <span class="spacer" />
      <Segmented label="復權" options={ADJUSTS} value={layout?.adjust} onChange={(adjust) => patch({ adjust })} />
      <ScaleControls services={services} ready={ready} />
    </div>
  );
}
