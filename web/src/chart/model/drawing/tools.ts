/** 每種繪圖工具的錨點數與能力；契約（drawing.schema.json）的對應表。 */
import type { DrawingTool } from "../../port";

export interface ToolSpec {
  /** 錨點數；null＝不定（2～500 個）。 */
  points: number | null;
  /** 可用 extend_left／extend_right。 */
  extend?: true;
  /** 以外框對角兩點定義：四角與四邊都可調。 */
  box?: true;
  /** 費波系列的預設比例。 */
  levels?: readonly number[];
  /** 沒指定樣式時的線寬。 */
  width?: number;
}

const RETRACEMENT = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1] as const;

export const TOOLS: Record<DrawingTool, ToolSpec> = {
  trend_line: { points: 2, extend: true },
  ray: { points: 2 },
  horizontal_line: { points: 1 },
  horizontal_ray: { points: 1 },
  vertical_line: { points: 1 },
  cross_line: { points: 1 },
  arrow: { points: 2 },
  parallel_channel: { points: 3, extend: true },
  rectangle: { points: 2, box: true },
  ellipse: { points: 2, box: true },
  triangle: { points: 3 },
  polyline: { points: null },
  brush: { points: null },
  highlighter: { points: null, width: 16 },
  fib_retracement: { points: 2, extend: true, levels: RETRACEMENT, width: 1 },
  fib_extension: { points: 3, extend: true, levels: [0, 0.382, 0.618, 1, 1.272, 1.618, 2.618], width: 1 },
  fib_channel: { points: 3, extend: true, levels: [0, 0.382, 0.5, 0.618, 1, 1.618], width: 1 },
  long_position: { points: 3, width: 1 },
  short_position: { points: 3, width: 1 },
  text: { points: 1, width: 1 },
  callout: { points: 2, width: 1 },
  price_label: { points: 1, width: 1 },
  measure: { points: 2, width: 1 },
  limit_price: { points: 1 },
};

export const DEFAULT_WIDTH = 2;

export const isPosition = (tool: DrawingTool): boolean => tool === "long_position" || tool === "short_position";
/** 手繪：點存非整根的位置。 */
export const isFreehand = (tool: DrawingTool): boolean => tool === "brush" || tool === "highlighter";
export const hasText = (tool: DrawingTool): boolean => tool === "text" || tool === "callout";
export const MAX_POINTS = 500;

/** 畫面上放幾個點就成立；null＝由使用者結束。部位點一下就放好。 */
export const placements = (tool: DrawingTool): number | null => (isPosition(tool) ? 1 : TOOLS[tool].points);
