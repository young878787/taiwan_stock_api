/** 深／淺色主題。台股慣例：漲紅跌綠；底色、字色、漲跌、主色同 styles/tokens.css（單元測試比對）。 */
import type { DeepPartial, OverlayStyle, Styles } from "klinecharts";

import type { DrawingStyle } from "../../data";
import type { ChartType, ThemeName } from "../port";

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
    up: "#cf3844",
    down: "#157f5f",
    flat: "#666d80",
    text: "#2b2f3a",
    grid: "#f0f1f5",
    background: "#ffffff",
    drawing: "#4c6ef5",
    lines: ["#e8890c", "#2f7ed8", "#a44bc4", "#0c8599"],
  },
  dark: {
    up: "#ff7b82",
    down: "#45c79a",
    flat: "#9aa2b6",
    text: "#e4e7ef",
    grid: "#20242f",
    background: "#14161d",
    drawing: "#6f8bff",
    lines: ["#ffa94d", "#5fb0f7", "#cf8bea", "#45c9d8"],
  },
};

/** canvas 不繼承 CSS 字型，每個文字樣式都要指定；順序同 tokens.css 的 --font。 */
export const FONT_FAMILY = '"Inter Variable", "Huninn", "PingFang TC", "Microsoft JhengHei", system-ui, sans-serif';

const CANDLE_TYPES = { candle: "candle_solid", hollow: "candle_up_stroke", ohlc: "ohlc", area: "area" } as const;

export function chartStyles(theme: ThemeName, type: ChartType): DeepPartial<Styles> {
  const p = PALETTES[theme];
  const family = FONT_FAMILY;
  const axis = { axisLine: { color: p.grid }, tickLine: { show: false }, tickText: { color: p.flat, family, size: 11 } };
  const cross = {
    line: { color: p.flat, dashedValue: [3, 3] },
    text: { family, size: 11, color: p.background, backgroundColor: p.text, borderColor: p.text, borderRadius: 4 },
  };
  return {
    grid: { horizontal: { color: p.grid, style: "solid" }, vertical: { color: p.grid, style: "solid" } },
    candle: {
      type: CANDLE_TYPES[type],
      area: {
        lineSize: 2,
        lineColor: p.drawing,
        backgroundColor: [
          { offset: 0, color: withAlpha(p.drawing, "05") },
          { offset: 1, color: withAlpha(p.drawing, "33") },
        ],
        point: { show: false },
      },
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
      priceMark: {
        high: { color: p.flat, textFamily: family, textSize: 11 },
        low: { color: p.flat, textFamily: family, textSize: 11 },
        last: {
          upColor: p.up,
          downColor: p.down,
          noChangeColor: p.flat,
          text: { family, size: 11, borderRadius: 4, color: p.background },
        },
      },
      tooltip: { legend: { color: p.text, family }, title: { color: p.text, family } },
    },
    indicator: { tooltip: { legend: { color: p.text, family }, title: { color: p.text, family } } },
    xAxis: axis,
    yAxis: axis,
    separator: { color: p.grid },
    crosshair: { horizontal: cross, vertical: cross },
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
      family: FONT_FAMILY,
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
