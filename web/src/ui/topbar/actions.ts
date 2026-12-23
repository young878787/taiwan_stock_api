/** 頂欄與指令面板共用的選項與動作。 */
import type { ChartType } from "../../chart";

export const CHART_TYPES: readonly (readonly [ChartType, string])[] = [
  ["candle", "實心 K 棒"],
  ["hollow", "空心 K 棒（上漲空心）"],
  ["ohlc", "美國線"],
  ["area", "收盤面積圖"],
];

export const toggleFullscreen = (): Promise<void> => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());
