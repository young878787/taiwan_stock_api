/** 樣式的個別控制項（浮動列與設定面板共用）：點開是小浮層，選了立即套用。 */
import { ALargeSmall, Baseline, PaintBucket, PenLine } from "lucide-preact";
import { useState } from "preact/hooks";

import type { DrawingStyle } from "../../data";
import { ICON } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import { opacityOf, rgbOf, SWATCHES, withOpacity } from "./colors";
import { DEFAULT_FONT_SIZE, FONT_SIZES } from "./tools";

interface Props {
  style: DrawingStyle | undefined;
  onChange: (style: DrawingStyle) => void;
}

/** 沒設定顏色時，圖表用主題的主色（同 --accent，單元測試比對）。 */
const themeColor = () => getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#4c6ef5";
/** 沒設定填色時，圖表用線色的 15%。 */
const DEFAULT_FILL_OPACITY = 15;

function Palette({ value, onPick }: { value: string; onPick: (rgb: string) => void }) {
  return (
    <>
      <div class="swatches">
        {SWATCHES.map(([name, color]) => (
          <button
            key={color}
            type="button"
            class="swatch"
            style={{ "--swatch": color }}
            aria-label={name}
            title={name}
            aria-pressed={rgbOf(value) === color}
            onClick={() => onPick(color)}
          />
        ))}
      </div>
      <label class="custom-color">
        自訂顏色
        <input type="color" value={rgbOf(value)} onChange={(e) => onPick(e.currentTarget.value)} />
      </label>
    </>
  );
}

export function ColorControl({ style, kind, onChange }: Props & { kind: "line" | "text" }) {
  const Icon = kind === "text" ? Baseline : PenLine;
  return (
    <Popover
      label={kind === "text" ? "文字顏色" : "線條顏色"}
      keepOpen
      trigger={
        <span class="color-icon" style={{ "--swatch": style?.color ?? "var(--accent)" }}>
          <Icon {...ICON} size={16} />
        </span>
      }
    >
      <Palette value={style?.color ?? themeColor()} onPick={(color) => onChange({ color })} />
    </Popover>
  );
}

export function FillControl({ style, onChange }: Props) {
  const fill = style?.fill ?? withOpacity(style?.color ?? themeColor(), DEFAULT_FILL_OPACITY);
  const opacity = opacityOf(fill);
  const [dragged, setDragged] = useState<number | null>(null);
  return (
    <Popover
      label="填色"
      keepOpen
      trigger={
        <span class="color-icon" style={{ "--swatch": rgbOf(fill) }}>
          <PaintBucket {...ICON} size={16} />
        </span>
      }
    >
      {/* 目前是全透明時，點色票要看得到顏色 */}
      <Palette value={fill} onPick={(color) => onChange({ fill: withOpacity(color, opacity || DEFAULT_FILL_OPACITY) })} />
      <label class="opacity">
        不透明度
        <input
          type="range"
          min={0}
          max={100}
          value={opacity}
          onInput={(e) => setDragged(Number(e.currentTarget.value))}
          onChange={(e) => {
            setDragged(null);
            onChange({ fill: withOpacity(fill, Number(e.currentTarget.value)) });
          }}
        />
        <output>{dragged ?? opacity}%</output>
      </label>
    </Popover>
  );
}

const DASHES = [
  ["solid", "實線", undefined],
  ["dashed", "虛線", "6 4"],
  ["dotted", "點線", "2 3"],
] as const;

const Line = ({ width = 2, dash, size = 22 }: { width?: number; dash?: string | undefined; size?: number }) => (
  <svg width={size} height="16" viewBox={`0 0 ${size} 16`} aria-hidden="true">
    <path d={`M1 8H${size - 1}`} stroke="currentColor" stroke-width={Math.min(width, 14)} stroke-dasharray={dash} fill="none" />
  </svg>
);

export function WidthControl({ style, widths, onChange }: Props & { widths: readonly number[] }) {
  const current = style?.width ?? widths[0] ?? 1;
  return (
    <Popover label={`粗細：${current}px`} triggerClass="text-button bar-text" trigger={<><Line width={current} size={16} />{current}px</>}>
      {widths.map((width) => (
        <MenuItem key={width} checked={width === current} icon={<Line width={width} size={36} />} onSelect={() => onChange({ width })}>
          {width}px
        </MenuItem>
      ))}
    </Popover>
  );
}

export function DashControl({ style, onChange }: Props) {
  const current = DASHES.find(([id]) => id === (style?.dash ?? "solid")) ?? DASHES[0];
  return (
    <Popover label={`線型：${current[1]}`} trigger={<Line dash={current[2]} />}>
      {DASHES.map(([dash, name, pattern]) => (
        <MenuItem key={dash} checked={dash === current[0]} icon={<Line dash={pattern} size={36} />} onSelect={() => onChange({ dash })}>
          {name}
        </MenuItem>
      ))}
    </Popover>
  );
}

export function FontSizeControl({ style, onChange }: Props) {
  const current = style?.font_size ?? DEFAULT_FONT_SIZE;
  return (
    <Popover label={`字級：${current}`} triggerClass="text-button bar-text" trigger={<><ALargeSmall {...ICON} />{current}</>}>
      {FONT_SIZES.map((size) => (
        <MenuItem key={size} checked={size === current} onSelect={() => onChange({ font_size: size })}>
          {size}
        </MenuItem>
      ))}
    </Popover>
  );
}
