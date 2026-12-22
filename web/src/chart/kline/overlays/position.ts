/** 多單／空單：利潤與風險兩區、進場後走勢的深色底、標籤與四個把手。 */
import type { DrawingItem, DrawingPoint } from "../../../data";
import { displayPrice } from "../../model/drawing/drawings";
import type { Pixel } from "../../model/drawing/geometry";
import { positionOutcome, type Outcome } from "../../model/drawing/outcome";
import { positionLabels, summarizePosition } from "../../model/drawing/position";
import { withAlpha } from "../theme";
import { area, corners, handle, keepInside, label, line, type Builder, type SceneData } from "./common";
import type { Shape } from "./shapes";

/** 判定要逐根掃日 K：同一條線、同一份資料只算一次。 */
const outcomes = new WeakMap<DrawingItem, { days: SceneData["days"]; outcome: Outcome | null }>();

function outcomeOf(item: DrawingItem, { days, anchor }: SceneData): Outcome | null {
  const known = outcomes.get(item);
  if (known?.days === days) return known.outcome;
  const [entry, target, stop] = item.points as [DrawingPoint, DrawingPoint, DrawingPoint];
  const outcome = positionOutcome(
    {
      side: item.tool === "long_position" ? "long" : "short",
      entry: entry.price_raw,
      target: target.price_raw,
      stop: stop.price_raw,
      entryDate: entry.time,
      endDate: target.time,
    },
    days,
    anchor.events,
  );
  outcomes.set(item, { days, outcome });
  return outcome;
}

/** 走過的區間：進場點到結束點的深色底與虛線。 */
function progress(item: DrawingItem, entry: Pixel, data: SceneData, y: (value: number) => number, x: (index: number) => number): Shape[] {
  const outcome = outcomeOf(item, data);
  if (!outcome) return [];
  const { palette, anchor } = data;
  const [start] = item.points as [DrawingPoint];
  const end = {
    x: x(anchor.timeline.indexOf(outcome.date)),
    // 判定用的是進場日基準的價格，換成畫面價時也用進場日的因子
    y: y(displayPrice(outcome.price, start.time, anchor)),
  };
  // 比價格而不是比畫面高低：價格軸反轉時上下顛倒
  const gaining = item.tool === "long_position" ? outcome.price >= start.price_raw : outcome.price <= start.price_raw;
  const color = gaining ? palette.up : palette.down;
  const shapes: Shape[] = [
    { ...area(corners(entry, end), withAlpha(color, "3d")), inert: true },
    line(entry, end, { color: palette.flat, width: 1, dash: [4, 3] }, true),
  ];
  if (outcome.kind === "ambiguous") {
    shapes.push(
      label({ x: end.x + 6, y: end.y }, ["日K 無法判定先後"], { color: palette.text, size: 11, background: palette.grid, baseline: "middle", inert: true }),
    );
  }
  return shapes;
}

export const position: Builder = ({ item, at, frame, data, stroke, fontSize }) => {
  const [entry, target, stop] = at as [Pixel, Pixel, Pixel];
  const { palette } = data;
  const left = entry.x;
  // 週、月圖上兩端可能落在同一根
  const right = Math.max(target.x, left + 8);
  const [entryRaw, targetRaw, stopRaw] = item.points.map((p) => p.price_raw) as [number, number, number];
  const summary = summarizePosition(item.tool === "long_position" ? "long" : "short", entryRaw, targetRaw, stopRaw, item.params?.qty_lots ?? 1);
  const text = positionLabels(summary);
  const center = (left + right) / 2;
  const pill = (y: number, lines: string[], background: string, above: boolean | null) =>
    keepInside(
      label({ x: center, y }, lines, {
        color: palette.background,
        size: fontSize,
        background,
        align: "center",
        baseline: above === null ? "middle" : above ? "bottom" : "top",
      }),
      frame,
      left,
      right,
    );
  const zone = (to: number, color: string) => area(corners(entry, { x: right, y: to }), withAlpha(color, "24"));
  const edge = (y: number, color: string) => line({ x: left, y }, { x: right, y }, { ...stroke, color });
  return {
    shapes: [
      zone(target.y, palette.up),
      zone(stop.y, palette.down),
      ...progress(item, entry, data, frame.y, frame.x),
      edge(target.y, palette.up),
      edge(stop.y, palette.down),
      edge(entry.y, item.style?.color ?? palette.flat),
      pill(target.y + (target.y <= entry.y ? -4 : 4), [text.target], palette.up, target.y <= entry.y),
      pill(stop.y + (stop.y < entry.y ? -4 : 4), [text.stop], palette.down, stop.y < entry.y),
      pill(entry.y, [text.entry, text.ratio], palette.text, null),
    ],
    handles: [
      handle("entry", entry),
      handle("target", { x: left, y: target.y }, "ns-resize"),
      handle("stop", { x: left, y: stop.y }, "ns-resize"),
      handle("right", { x: right, y: entry.y }, "ew-resize"),
    ],
  };
};
