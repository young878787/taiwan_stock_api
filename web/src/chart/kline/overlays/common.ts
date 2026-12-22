/** 各工具共用的輸入、樣式與標籤排版。 */
import type { DrawingItem } from "../../../data";
import type { AnchorContext, DisplayPoint } from "../../model/drawing/drawings";
import type { Frame, Pixel } from "../../model/drawing/geometry";
import { DEFAULT_WIDTH, TOOLS } from "../../model/drawing/tools";
import type { Timeline } from "../../model/timeline";
import type { ChartBar } from "../../port";
import { withAlpha, type Palette } from "../theme";
import { textWidth } from "./paint";
import { LINE_HEIGHT, TEXT_PADDING, type Handle, type PathShape, type Scene, type Stroke, type TextShape } from "./shapes";

/** 線條以外的資料：畫面上的 K 棒，以及判定用的日 K 原始價。 */
export interface SceneData {
  anchor: AnchorContext;
  bars: readonly ChartBar[];
  /** 日 K 原始價與其時間軸（週、月圖時仍是日 K）。 */
  days: readonly ChartBar[];
  daily: Timeline;
  palette: Palette;
}

export interface BuildInput {
  item: DrawingItem;
  points: readonly DisplayPoint[];
  at: readonly Pixel[];
  frame: Frame;
  data: SceneData;
  stroke: Stroke;
  fill: string;
  fontSize: number;
}

export type Builder = (input: BuildInput) => Scene;

export const DEFAULT_FONT = 12;
const HIGHLIGHT_ALPHA = "59";

const DASHES = { solid: [], dashed: [6, 4], dotted: [1.5, 3] } as const;

/** 虛線間隔隨線寬放大，粗線才看得出是虛線。 */
export const dashPattern = (dash: keyof typeof DASHES, width: number): number[] => DASHES[dash].map((v) => v * Math.max(1, width / 1.5));

/** 契約的線條樣式 → 畫法；沒指定的用該工具的預設。 */
export function styleOf(item: DrawingItem, palette: Palette): { stroke: Stroke; fill: string; fontSize: number } {
  const { color = palette.drawing, width = TOOLS[item.tool].width ?? DEFAULT_WIDTH, dash = "solid", fill, font_size } = item.style ?? {};
  return {
    stroke: {
      color: item.tool === "highlighter" ? withAlpha(color, HIGHLIGHT_ALPHA) : color,
      width,
      dash: dashPattern(dash, width),
    },
    fill: fill ?? withAlpha(color.slice(0, 7), "24"),
    fontSize: font_size ?? DEFAULT_FONT,
  };
}

export const line = (a: Pixel, b: Pixel, stroke: Stroke, inert = false): PathShape => ({
  kind: "path",
  points: [a, b],
  stroke,
  ...(inert && { inert }),
});

export const area = (points: readonly Pixel[], fill: string, stroke?: Stroke): PathShape => ({
  kind: "path",
  points,
  closed: true,
  fill,
  ...(stroke && { stroke }),
});

export const corners = (a: Pixel, b: Pixel): Pixel[] => [a, { x: b.x, y: a.y }, b, { x: a.x, y: b.y }];

export const handle = (key: string, { x, y }: Pixel, cursor = "grab"): Handle => ({ key, x, y, cursor });
/** 每個錨點一個把手，鍵為序號。 */
export const anchorHandles = (at: readonly Pixel[]): Handle[] => at.map((p, i) => handle(String(i), p));

export interface LabelOptions {
  color: string;
  size?: number;
  background?: string;
  border?: Stroke;
  /** 對齊點在文字框的哪裡；預設左、上。 */
  align?: "left" | "center" | "right";
  baseline?: "top" | "middle" | "bottom";
  inert?: boolean;
}

/** 文字框：依內容量大小並對齊到 at。 */
export function label(at: Pixel, lines: readonly string[], options: LabelOptions): TextShape {
  const { color, size = DEFAULT_FONT, align = "left", baseline = "top", background, border, inert } = options;
  const width = Math.max(...lines.map((text) => textWidth(text, size))) + TEXT_PADDING.x * 2;
  const height = lines.length * size * LINE_HEIGHT + TEXT_PADDING.y * 2;
  return {
    kind: "text",
    x: at.x - { left: 0, center: width / 2, right: width }[align],
    y: at.y - { top: 0, middle: height / 2, bottom: height }[baseline],
    width,
    height,
    lines,
    size,
    color,
    ...(background && { background }),
    ...(border && { border }),
    ...(align === "center" && { center: true }),
    ...(inert && { inert }),
  };
}

/** 圖形在畫面內時，把標籤左右移進畫面，免得被價格軸裁掉。 */
export function keepInside(shape: TextShape, frame: Frame, left: number, right: number): TextShape {
  if (right < 0 || left > frame.width) return shape;
  return { ...shape, x: Math.max(4, Math.min(shape.x, frame.width - shape.width - 4)) };
}

export const priceText = (value: number): string => value.toFixed(2);
