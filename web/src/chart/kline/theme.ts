/** 深／淺色主題。台股慣例：漲紅跌綠；底色、字色、漲跌、主色同 styles/tokens.css（單元測試比對）。 */
import type { DeepPartial, Styles } from "klinecharts";

import type { ChartType, ThemeName } from "../port";

export interface Palette {
  up: string;
  down: string;
  flat: string;
  text: string;
  grid: string;
  /** 主圖與副圖、副圖之間的分隔線；要比格線明顯。 */
  separator: string;
  background: string;
  /** 線條的預設色。 */
  drawing: string;
  /** 指標線的預設色，依清單與輸出順序輪用；六色，均線組的六條線不重複。 */
  lines: string[];
}

export const PALETTES: Record<ThemeName, Palette> = {
  light: {
    up: "#cf3844",
    down: "#157f5f",
    flat: "#666d80",
    text: "#2b2f3a",
    grid: "#f0f1f5",
    separator: "#a3abbd",
    background: "#ffffff",
    drawing: "#4c6ef5",
    lines: ["#e8890c", "#2f7ed8", "#a44bc4", "#0c8599", "#d6458b", "#8d6243"],
  },
  dark: {
    up: "#ff7b82",
    down: "#45c79a",
    flat: "#9aa2b6",
    text: "#e4e7ef",
    grid: "#20242f",
    separator: "#5d667d",
    background: "#14161d",
    drawing: "#6f8bff",
    lines: ["#ffa94d", "#5fb0f7", "#cf8bea", "#45c9d8", "#f78fc0", "#b98a63"],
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
    separator: { size: 2, color: p.separator },
    crosshair: { horizontal: cross, vertical: cross },
  };
}

/** #rrggbb(aa) 加上透明度（原本帶 alpha 的顏色維持原樣）。 */
export const withAlpha = (color: string, alpha: string): string => (color.length === 7 ? `${color}${alpha}` : color);
