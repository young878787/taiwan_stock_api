/** 線條的基本圖形與命中判定；所有工具都由這幾種圖形組成。 */
import { distanceToSegment, insidePolygon, type Pixel } from "../../model/drawing/geometry";

export interface Stroke {
  color: string;
  width: number;
  /** 空陣列＝實線。 */
  dash: readonly number[];
}

export interface PathShape {
  kind: "path";
  points: readonly Pixel[];
  closed?: boolean;
  /** 圓角接點與端點、以曲線連接（手繪）。 */
  smooth?: boolean;
  stroke?: Stroke;
  fill?: string;
  /** 只畫、不可點（色帶、輔助線）。 */
  inert?: boolean;
}

export interface EllipseShape {
  kind: "ellipse";
  center: Pixel;
  rx: number;
  ry: number;
  stroke: Stroke;
  fill: string;
}

export interface TextShape {
  kind: "text";
  /** 外框左上角與大小（含內距）。 */
  x: number;
  y: number;
  width: number;
  height: number;
  lines: readonly string[];
  size: number;
  color: string;
  background?: string;
  border?: Stroke;
  center?: boolean;
  inert?: boolean;
}

export type Shape = PathShape | EllipseShape | TextShape;

/** 拖這個鍵的把手等於拖整條線。 */
export const BODY = "body";

export interface Handle extends Pixel {
  key: string;
  cursor: string;
}

export interface Scene {
  shapes: Shape[];
  handles: Handle[];
}

/** 文字框的內距與行高（相對字級）。 */
export const TEXT_PADDING = { x: 6, y: 4 };
export const LINE_HEIGHT = 1.35;

/** 命中範圍（像素）：線的兩側各 6，把手半徑 9。 */
export const LINE_REACH = 6;
export const HANDLE_REACH = 9;

function hitPath(shape: PathShape, at: Pixel): boolean {
  if (shape.inert) return false;
  if (shape.fill && shape.closed && insidePolygon(at, shape.points)) return true;
  if (!shape.stroke) return false;
  const reach = LINE_REACH + shape.stroke.width / 2;
  const { points, closed } = shape;
  for (let i = closed ? 0 : 1; i < points.length; i++) {
    const a = points[i === 0 ? points.length - 1 : i - 1] as Pixel;
    if (distanceToSegment(at, a, points[i] as Pixel) <= reach) return true;
  }
  return false;
}

/** 填色區內與外框附近都算命中。 */
function hitEllipse({ center, rx, ry, stroke }: EllipseShape, at: Pixel): boolean {
  const reach = LINE_REACH + stroke.width / 2;
  return ((at.x - center.x) / (rx + reach)) ** 2 + ((at.y - center.y) / (ry + reach)) ** 2 <= 1;
}

const hitText = (shape: TextShape, at: Pixel): boolean =>
  !shape.inert &&
  at.x >= shape.x - 2 &&
  at.x <= shape.x + shape.width + 2 &&
  at.y >= shape.y - 2 &&
  at.y <= shape.y + shape.height + 2;

export function hitShape(shape: Shape, at: Pixel): boolean {
  switch (shape.kind) {
    case "path":
      return hitPath(shape, at);
    case "ellipse":
      return hitEllipse(shape, at);
    case "text":
      return hitText(shape, at);
  }
}

export function hitHandle(scene: Scene, at: Pixel): Handle | null {
  let best: Handle | null = null;
  let nearest = HANDLE_REACH;
  for (const handle of scene.handles) {
    const d = Math.hypot(handle.x - at.x, handle.y - at.y);
    if (d <= nearest) [best, nearest] = [handle, d];
  }
  return best;
}
