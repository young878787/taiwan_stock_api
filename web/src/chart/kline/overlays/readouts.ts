/** 由資料算出內容的工具：量尺、漲跌停價線。 */
import type { DrawingPoint } from "../../../data";
import { displayPrice, type DisplayPoint } from "../../model/drawing/drawings";
import type { Pixel } from "../../model/drawing/geometry";
import { limitPrices } from "../../model/drawing/limits";
import { measureLabels, measureStats } from "../../model/drawing/measure";
import { withAlpha } from "../theme";
import { anchorHandles, area, corners, keepInside, label, line, priceText, type Builder } from "./common";
import { arrowHead } from "./lines";
import type { Shape } from "./shapes";

export const measure: Builder = ({ item, at, points, frame, data, stroke, fontSize }) => {
  const [a, b] = at as [Pixel, Pixel];
  const { palette, bars, anchor } = data;
  const stats = measureStats(
    item.points as unknown as [DrawingPoint, DrawingPoint],
    points as unknown as [DisplayPoint, DisplayPoint],
    bars,
    anchor.adjust,
    anchor.events,
  );
  const color = item.style?.color ?? (stats.change >= 0 ? palette.up : palette.down);
  const thin = { ...stroke, color };
  const [mx, my] = [(a.x + b.x) / 2, (a.y + b.y) / 2];
  const shapes: Shape[] = [area(corners(a, b), item.style?.fill ?? withAlpha(color, "1f"))];
  const [top, bottom] = [{ x: mx, y: a.y }, { x: mx, y: b.y }];
  const [left, right] = [{ x: a.x, y: my }, { x: b.x, y: my }];
  if (a.y !== b.y) shapes.push(line(top, bottom, thin, true), { ...arrowHead(top, bottom, thin), inert: true } as Shape);
  if (a.x !== b.x) shapes.push(line(left, right, thin, true), { ...arrowHead(left, right, thin), inert: true } as Shape);
  const rising = b.y <= a.y;
  shapes.push(
    keepInside(
      label({ x: mx, y: b.y + (rising ? -8 : 8) }, measureLabels(stats), {
        color: palette.background,
        size: fontSize,
        background: color,
        align: "center",
        baseline: rising ? "bottom" : "top",
      }),
      frame,
      Math.min(a.x, b.x),
      Math.max(a.x, b.x),
    ),
  );
  return { shapes, handles: anchorHandles(at) };
};

/** 短線的半寬：至少看得到，放大時約兩根。 */
const reach = (barSpace: number): number => Math.max(18, barSpace * 1.5);

/** 該日的漲停與跌停價；算不出來時在錨點標「—」。 */
export const limitPrice: Builder = ({ item, at, frame, data, stroke, fontSize }) => {
  const [{ x, y }] = at as [Pixel];
  const [point] = item.points as [DrawingPoint];
  const { palette, days, daily, anchor } = data;
  const limits = limitPrices(point.time, days, daily, anchor.events);
  if (!limits) {
    const none = label({ x, y }, ["漲跌停 —"], { color: palette.background, size: fontSize, background: palette.flat, align: "center", baseline: "middle" });
    return { shapes: [none], handles: anchorHandles(at) };
  }
  const half = reach(frame.barSpace);
  const row = (name: string, price: number, color: string, above: boolean): Shape[] => {
    const level = frame.y(displayPrice(price, point.time, anchor));
    return [
      line({ x: x - half, y: level }, { x: x + half, y: level }, { ...stroke, color }),
      label({ x, y: level + (above ? -3 : 3) }, [`${name} ${priceText(price)}`], {
        color,
        size: fontSize,
        align: "center",
        baseline: above ? "bottom" : "top",
      }),
    ];
  };
  const [up, down] = [limits.up, limits.down].map((price) => frame.y(displayPrice(price, point.time, anchor))) as [number, number];
  // 價格軸反轉時漲停在下面，文字要跟著放到外側
  const upright = up <= down;
  return {
    shapes: [
      line({ x, y: up }, { x, y: down }, { color: palette.flat, width: 1, dash: [2, 3] }),
      ...row("漲停", limits.up, palette.up, upright),
      ...row("跌停", limits.down, palette.down, !upright),
    ],
    handles: anchorHandles([{ x, y: (up + down) / 2 }]),
  };
};
