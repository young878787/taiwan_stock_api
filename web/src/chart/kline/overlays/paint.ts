/** 把圖形畫到 canvas；文字寬度也在這裡量（同一套字型設定）。 */
import type { Pixel } from "../../model/drawing/geometry";
import { FONT_FAMILY } from "../theme";
import { LINE_HEIGHT, TEXT_PADDING, type Handle, type PathShape, type Shape, type Stroke, type TextShape } from "./shapes";

const HANDLE_RADIUS = 5;

const font = (size: number): string => `${size}px ${FONT_FAMILY}`;

let ruler: CanvasRenderingContext2D | null = null;
const widths = new Map<string, number>();

export function textWidth(text: string, size: number): number {
  const key = `${size}|${text}`;
  const known = widths.get(key);
  if (known !== undefined) return known;
  ruler ??= document.createElement("canvas").getContext("2d");
  if (!ruler) return text.length * size;
  ruler.font = font(size);
  const width = ruler.measureText(text).width;
  // 拖動時標籤數字一直變：只留最近的量測結果
  if (widths.size > 4000) widths.clear();
  widths.set(key, width);
  return width;
}

/** 字型載入後寬度會變，要重量。 */
export const clearTextWidths = (): void => widths.clear();

function applyStroke(ctx: CanvasRenderingContext2D, stroke: Stroke, extra: number): void {
  ctx.strokeStyle = stroke.color;
  ctx.lineWidth = stroke.width + extra;
  ctx.setLineDash([...stroke.dash]);
}

/** 水平、垂直線對齊像素格，1px 的線才不會糊成兩格。 */
function crisp(points: readonly Pixel[], width: number): readonly Pixel[] {
  const [a, b] = points as [Pixel, Pixel];
  if (points.length !== 2 || (Math.abs(a.x - b.x) > 0.01 && Math.abs(a.y - b.y) > 0.01)) return points;
  const half = Math.round(width) % 2 === 1 ? 0.5 : 0;
  const align = (v: number) => Math.round(v - half) + half;
  return a.y === b.y ? points.map((p) => ({ x: p.x, y: align(p.y) })) : points.map((p) => ({ x: align(p.x), y: p.y }));
}

function tracePath(ctx: CanvasRenderingContext2D, shape: PathShape, width: number): void {
  const points = shape.closed ? shape.points : crisp(shape.points, width);
  ctx.beginPath();
  points.forEach((p, i) => {
    const next = points[i + 1];
    if (i === 0) ctx.moveTo(p.x, p.y);
    else if (shape.smooth && next) ctx.quadraticCurveTo(p.x, p.y, (p.x + next.x) / 2, (p.y + next.y) / 2);
    else ctx.lineTo(p.x, p.y);
  });
  if (shape.closed) ctx.closePath();
}

function paintText(ctx: CanvasRenderingContext2D, shape: TextShape, halo: string | undefined): void {
  const { x, y, width, height, size, lines, background, border } = shape;
  if (background || border) {
    ctx.beginPath();
    ctx.roundRect(x, y, width, height, 4);
    if (background) {
      ctx.fillStyle = background;
      ctx.fill();
    }
    if (border) {
      applyStroke(ctx, border, 0);
      ctx.stroke();
    }
  }
  ctx.font = font(size);
  ctx.fillStyle = shape.color;
  ctx.textBaseline = "middle";
  ctx.textAlign = shape.center ? "center" : "left";
  const left = shape.center ? x + width / 2 : x + TEXT_PADDING.x;
  const top = y + (height - lines.length * size * LINE_HEIGHT) / 2;
  lines.forEach((line, i) => {
    const middle = top + size * LINE_HEIGHT * (i + 0.5);
    // 沒有底色的字直接壓在 K 棒上：描一圈底色才讀得出來
    if (halo && !background) {
      ctx.strokeStyle = halo;
      ctx.lineWidth = 3;
      ctx.lineJoin = "round";
      ctx.strokeText(line, left, middle);
    }
    ctx.fillText(line, left, middle);
  });
}

/** emphasis：滑過時線條加粗的像素；halo：沒有底色的文字外圍描邊的顏色。 */
export function paintShape(ctx: CanvasRenderingContext2D, shape: Shape, emphasis = 0, halo?: string): void {
  ctx.save();
  if (shape.kind === "text") paintText(ctx, shape, halo);
  else {
    const extra = shape.kind === "path" && shape.inert ? 0 : emphasis;
    if (shape.kind === "path") {
      ctx.lineJoin = shape.smooth || shape.closed ? "round" : "miter";
      ctx.lineCap = shape.smooth ? "round" : "butt";
      tracePath(ctx, shape, shape.stroke?.width ?? 1);
    } else {
      ctx.beginPath();
      ctx.ellipse(shape.center.x, shape.center.y, shape.rx, shape.ry, 0, 0, Math.PI * 2);
    }
    if (shape.fill) {
      ctx.fillStyle = shape.fill;
      ctx.fill();
    }
    if (shape.stroke && shape.stroke.width > 0) {
      applyStroke(ctx, shape.stroke, extra);
      ctx.stroke();
    }
  }
  ctx.restore();
}

/** 白底描邊的圓形把手。 */
export function paintHandles(ctx: CanvasRenderingContext2D, handles: readonly Handle[], color: string): void {
  ctx.save();
  ctx.fillStyle = "#ffffff";
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  for (const { x, y } of handles) {
    ctx.beginPath();
    ctx.arc(x, y, HANDLE_RADIUS, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  ctx.restore();
}
