/** 繪圖的像素幾何：座標換算、距離、延伸、角度吸附、折線簡化。不依賴圖表函式庫。 */

export interface Pixel {
  x: number;
  y: number;
}

/** 價格軸的刻度方式；百分比軸在畫面上仍是價格的線性函數。 */
export type AxisScale = "linear" | "log";

/** 主圖目前的可見範圍 → 第幾根（可為小數）與價格 ↔ 像素。不取整，拖動才不會累積誤差。 */
export interface Frame {
  width: number;
  height: number;
  /** 一根 K 棒的寬度。 */
  barSpace: number;
  x(index: number): number;
  y(value: number): number;
  indexAt(x: number): number;
  valueAt(y: number): number;
}

export function createFrame(options: {
  width: number;
  height: number;
  barSpace: number;
  /** 第 0 根中心的像素位置。 */
  origin: number;
  /** 上緣與下緣的價格。 */
  top: number;
  bottom: number;
  scale: AxisScale;
}): Frame {
  const { width, height, barSpace, origin, scale } = options;
  const log = scale === "log" && options.top > 0 && options.bottom > 0;
  const to = (value: number) => (log ? Math.log(Math.max(value, 1e-6)) : value);
  const top = to(options.top);
  const span = to(options.bottom) - top || 1;
  return {
    width,
    height,
    barSpace,
    x: (index) => origin + index * barSpace,
    y: (value) => ((to(value) - top) / span) * height,
    indexAt: (x) => (x - origin) / barSpace,
    valueAt: (y) => {
      const value = top + (y / height) * span;
      return log ? Math.exp(value) : value;
    },
  };
}

export const distance = (a: Pixel, b: Pixel): number => Math.hypot(a.x - b.x, a.y - b.y);

export function distanceToSegment(p: Pixel, a: Pixel, b: Pixel): number {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const length = dx * dx + dy * dy;
  const t = length === 0 ? 0 : Math.min(1, Math.max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / length));
  return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy);
}

export function insidePolygon(p: Pixel, points: readonly Pixel[]): boolean {
  let inside = false;
  points.forEach((a, i) => {
    const b = points[(i + points.length - 1) % points.length] as Pixel;
    if (a.y > p.y !== b.y > p.y && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) inside = !inside;
  });
  return inside;
}

/** a→b 的直線在 x 處的高度；垂直線取 a 的高度。 */
export const lineY = (a: Pixel, b: Pixel, x: number): number =>
  a.x === b.x ? a.y : a.y + ((b.y - a.y) * (x - a.x)) / (b.x - a.x);

/**
 * 從 from 沿著 from→through 的方向延伸到畫面外（略超出邊緣，端點不會露出來）。
 * spread 為跟著延伸的平行線離這條線多遠：它們也要到得了畫面外。
 */
export function extendTo(from: Pixel, through: Pixel, size: { width: number; height: number }, spread = 0): Pixel {
  const [dx, dy] = [through.x - from.x, through.y - from.y];
  if (dx === 0 && dy === 0) return through;
  const margin = 50 + spread;
  const steps: number[] = [];
  if (dx !== 0) steps.push(((dx > 0 ? size.width + margin : -margin) - from.x) / dx);
  if (dy !== 0) steps.push(((dy > 0 ? size.height + margin : -margin) - from.y) / dy);
  // 起點已在該方向的邊緣外時為負值：至少畫到原本的端點
  const reach = Math.max(1, Math.min(...steps));
  return { x: from.x + dx * reach, y: from.y + dy * reach };
}

/** 左右延伸：left／right 指畫面方向，與兩點的先後無關。 */
export function extendLine(a: Pixel, b: Pixel, left: boolean, right: boolean, size: { width: number; height: number }, spread = 0): [Pixel, Pixel] {
  const forward = b.x > a.x || (b.x === a.x && b.y <= a.y);
  const [extendA, extendB] = forward ? [left, right] : [right, left];
  return [extendA ? extendTo(b, a, size, spread) : a, extendB ? extendTo(a, b, size, spread) : b];
}

/** 按住 Shift：把 to 吸附到以 from 為中心的水平、垂直或 45 度；diagonal 時只取 45 度（正方形、圓）。 */
export function snapAngle(from: Pixel, to: Pixel, diagonal = false): Pixel {
  const [dx, dy] = [to.x - from.x, to.y - from.y];
  const [width, height] = [Math.abs(dx), Math.abs(dy)];
  // 22.5 度為分界
  const limit = Math.tan(Math.PI / 8);
  if (!diagonal && height <= width * limit) return { x: to.x, y: from.y };
  if (!diagonal && width <= height * limit) return { x: from.x, y: to.y };
  return { x: to.x, y: from.y + (dy < 0 ? -1 : 1) * width };
}

/** Ramer–Douglas–Peucker：去掉離折線不到 tolerance 的點，頭尾保留。 */
export function simplify<T extends Pixel>(points: readonly T[], tolerance: number): T[] {
  if (points.length <= 2) return [...points];
  const keep = new Uint8Array(points.length);
  keep[0] = keep[points.length - 1] = 1;
  const stack: [number, number][] = [[0, points.length - 1]];
  for (let range = stack.pop(); range; range = stack.pop()) {
    const [first, last] = range;
    let farthest = -1;
    let most = tolerance;
    for (let i = first + 1; i < last; i++) {
      const d = distanceToSegment(points[i] as T, points[first] as T, points[last] as T);
      if (d > most) [farthest, most] = [i, d];
    }
    if (farthest < 0) continue;
    keep[farthest] = 1;
    stack.push([first, farthest], [farthest, last]);
  }
  return points.filter((_, i) => keep[i] === 1);
}

/** 簡化到不超過 limit 個點：放寬容許誤差直到符合。 */
export function simplifyTo<T extends Pixel>(points: readonly T[], tolerance: number, limit: number): T[] {
  let current = tolerance;
  let result = simplify(points, current);
  while (result.length > limit) {
    current *= 1.5;
    result = simplify(points, current);
  }
  return result;
}
