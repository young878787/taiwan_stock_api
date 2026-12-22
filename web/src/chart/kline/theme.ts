/** 深／淺色主題。台股慣例：漲紅跌綠。 */
import type { DeepPartial, OverlayStyle, Styles } from "klinecharts";

import type { DrawingStyle } from "../../data";
import type { ThemeName } from "../port";

export interface Palette {
  up: string;
  down: string;
  flat: string;
  text: string;
  grid: string;
  background: string;
  /** 線條的預設色。 */
  drawing: string;
  /** 指標線的預設色，依輸出順序。 */
  lines: string[];
}

export const PALETTES: Record<ThemeName, Palette> = {
  light: {
    up: "#e03e3e",
    down: "#1f9d55",
    flat: "#7d8590",
    text: "#24292f",
    grid: "#ebedf0",
    background: "#ffffff",
    drawing: "#2962ff",
    lines: ["#f08c00", "#1c7ed6", "#ae3ec9", "#0c8599"],
  },
  dark: {
    up: "#f25c5c",
    down: "#3ecf8e",
    flat: "#8b949e",
    text: "#c9d1d9",
    grid: "#21262d",
    background: "#0d1117",
    drawing: "#5b8cff",
    lines: ["#ffa94d", "#4dabf7", "#da77f2", "#3bc9db"],
  },
};

export function chartStyles(theme: ThemeName): DeepPartial<Styles> {
  const p = PALETTES[theme];
  const axis = { axisLine: { color: p.grid }, tickLine: { color: p.grid }, tickText: { color: p.flat } };
  return {
    grid: { horizontal: { color: p.grid }, vertical: { color: p.grid } },
    candle: {
      bar: {
        upColor: p.up,
        downColor: p.down,
        noChangeColor: p.flat,
        upBorderColor: p.up,
        downBorderColor: p.down,
        noChangeBorderColor: p.flat,
        upWickColor: p.up,
        downWickColor: p.down,
        noChangeWickColor: p.flat,
      },
      priceMark: { high: { color: p.flat }, low: { color: p.flat }, last: { upColor: p.up, downColor: p.down, noChangeColor: p.flat } },
      tooltip: { legend: { color: p.text }, title: { color: p.text } },
    },
    indicator: { tooltip: { legend: { color: p.text }, title: { color: p.text } } },
    xAxis: axis,
    yAxis: axis,
    separator: { color: p.grid },
    crosshair: { horizontal: { line: { color: p.flat } }, vertical: { line: { color: p.flat } } },
  };
}

/** #rrggbb(aa) 加上透明度（原本帶 alpha 的顏色維持原樣）。 */
export const withAlpha = (color: string, alpha: string): string => (color.length === 7 ? `${color}${alpha}` : color);

const DASH: Record<NonNullable<DrawingStyle["dash"]>, { style: "solid" | "dashed"; dashedValue: number[] }> = {
  solid: { style: "solid", dashedValue: [4, 4] },
  dashed: { style: "dashed", dashedValue: [6, 4] },
  dotted: { style: "dashed", dashedValue: [2, 3] },
};

/** 契約的線條樣式 → overlay 樣式；selected 時線加粗。 */
export function overlayStyles(style: DrawingStyle | undefined, theme: ThemeName, selected: boolean): DeepPartial<OverlayStyle> {
  const color = style?.color ?? PALETTES[theme].drawing;
  const size = (style?.width ?? 1) + (selected ? 1 : 0);
  const { style: kind, dashedValue } = DASH[style?.dash ?? "solid"];
  const fill = style?.fill ?? withAlpha(color, "26");
  return {
    line: { color, size, style: kind, dashedValue },
    rect: { style: "stroke_fill", color: fill, borderColor: color, borderSize: size, borderStyle: kind, borderDashedValue: dashedValue },
    polygon: { style: "stroke_fill", color: fill, borderColor: color, borderSize: size },
    text: {
      color,
      size: 12,
      style: "fill",
      backgroundColor: "transparent",
      borderColor: "transparent",
      borderSize: 0,
      paddingLeft: 2,
      paddingRight: 2,
      paddingTop: 1,
      paddingBottom: 1,
    },
    point: { color, activeColor: color, borderColor: withAlpha(color, "59"), activeBorderColor: withAlpha(color, "59") },
  };
}
