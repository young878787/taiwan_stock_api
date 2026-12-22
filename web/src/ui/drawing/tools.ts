/** 每種工具有哪些可調項目，以及清單上的摘要。 */
import type { DrawingTool } from "../../chart";
import type { DrawingItem } from "../../data";

export type SettingsTab = "content" | "style" | "points";

export interface ToolTraits {
  /** color 的意義：線色或文字色；null＝顏色由漲跌決定，不給調。 */
  color: "line" | "text" | null;
  widths: readonly number[];
  fill: boolean;
  dash: boolean;
  font: boolean;
  extend: boolean;
  middle: boolean;
  /** 內容分頁：文字、費波比例、部位張數。 */
  content: "text" | "levels" | "position" | null;
  /** 可改的座標；null＝手繪，不提供。 */
  points: "both" | "price" | "date" | null;
}

const LINE: ToolTraits = {
  color: "line",
  widths: [1, 2, 3, 4],
  fill: false,
  dash: true,
  font: false,
  extend: false,
  middle: false,
  content: null,
  points: "both",
};
const SHAPE: ToolTraits = { ...LINE, fill: true };
const FIB: ToolTraits = { ...LINE, fill: true, content: "levels" };
const POSITION: ToolTraits = { ...LINE, color: null, widths: [], dash: false, content: "position" };
const TEXT: ToolTraits = { ...LINE, color: "text", widths: [], dash: false, font: true, content: "text" };

export const TRAITS: Record<DrawingTool, ToolTraits> = {
  trend_line: { ...LINE, extend: true },
  ray: LINE,
  horizontal_line: { ...LINE, points: "price" },
  horizontal_ray: LINE,
  vertical_line: { ...LINE, points: "date" },
  cross_line: LINE,
  arrow: LINE,
  parallel_channel: { ...SHAPE, extend: true, middle: true },
  rectangle: SHAPE,
  ellipse: SHAPE,
  triangle: SHAPE,
  polyline: LINE,
  brush: { ...LINE, dash: false, points: null },
  highlighter: { ...LINE, widths: [8, 12, 18, 26], dash: false, points: null },
  fib_retracement: FIB,
  fib_extension: FIB,
  fib_channel: FIB,
  long_position: POSITION,
  short_position: POSITION,
  text: TEXT,
  callout: { ...TEXT, fill: true },
  price_label: { ...TEXT, content: null },
  measure: { ...LINE, color: null, widths: [], dash: false },
  limit_price: { ...LINE, color: null, points: "date" },
};

/** 有任何外觀可調；部位與量尺的顏色固定跟漲跌走。 */
export const hasStyle = ({ color, fill, widths, dash, font, extend }: ToolTraits): boolean =>
  color !== null || fill || widths.length > 0 || dash || font || extend;

export const TAB_NAMES = { text: "文字", levels: "比例", position: "部位" } as const;
export const DEFAULT_FONT_SIZE = 12;
export const FONT_SIZES = [10, 12, 14, 16, 20, 24, 32, 40] as const;

/** 雙擊線條先看哪一頁：有文字或張數的先改內容。 */
export const firstTab = (tool: DrawingTool): SettingsTab => {
  const { content } = TRAITS[tool];
  if (content === "text" || content === "position") return "content";
  return hasStyle(TRAITS[tool]) ? "style" : "points";
};

/** 錨點的名稱。 */
export function pointNames(tool: DrawingTool, count: number): string[] {
  if (TRAITS[tool].content === "position") return ["進場", "目標", "停損"];
  if (count === 1) return ["位置"];
  return Array.from({ length: count }, (_, i) => `點 ${i + 1}`);
}

export const priceText = (value: number): string => String(Math.round(value * 100) / 100);

/** 清單上的摘要：文字內容，或錨點的日期與原始價。 */
export function describe(item: DrawingItem): string {
  const { points } = item;
  const first = points[0];
  const last = points.at(-1);
  if (!first || !last) return "";
  const { content, points: editable } = TRAITS[item.tool];
  if (content === "text") return `${item.text ?? ""}｜${first.time}`;
  if (editable === null || points.length > 3) return `${first.time} → ${last.time}`;
  if (editable === "price") return priceText(first.price_raw);
  if (editable === "date") return first.time;
  return points.map((p) => `${p.time} ${priceText(p.price_raw)}`).join(" → ");
}
