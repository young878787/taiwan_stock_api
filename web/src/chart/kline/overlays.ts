/**
 * 九種繪圖工具 → overlay。趨勢線、水平線、射線、平行通道用函式庫內建；
 * 費波那契（內建比例寫死）、矩形、文字（內建註記不能選取拖動）、多空部位自訂。
 */
import { registerOverlay, utils, type OverlayFigure, type OverlayTemplate } from "klinecharts";

import type { DrawingTool } from "../port";
import type { DisplayPoint } from "../model/drawing/drawings";
import { withAlpha } from "./theme";

export const OVERLAY_NAMES: Partial<Record<DrawingTool, string>> = {
  trend_line: "segment",
  horizontal_line: "horizontalStraightLine",
  ray: "rayLine",
  parallel_channel: "parallelStraightLine",
  fib_retracement: "ks_fib",
  rectangle: "ks_rect",
  text: "ks_text",
  long_position: "ks_position",
  short_position: "ks_position",
};

export interface FibData {
  levels: number[];
  precision: number;
}
export interface TextData {
  text: string;
}
export interface PositionData {
  /** 由目前畫面位置（拖動中即時）算出的標籤。 */
  labels(points: DisplayPoint[]): { entry: string; target: string; stop: string; ratio: string };
  profit: string;
  loss: string;
}

export const MARKER_OVERLAY = "ks_marker";

export interface MarkerData {
  kind: "entry" | "exit";
  text: string;
  color: string;
}

const points2 = { totalStep: 3, needDefaultPointFigure: true };

/** 買點標在錨點下方、賣點標在上方（實心底色標籤）；不接收事件，才不會擋住繪圖。 */
const marker: OverlayTemplate<MarkerData> = {
  name: MARKER_OVERLAY,
  totalStep: 2,
  needDefaultPointFigure: false,
  createPointFigures: ({ overlay, coordinates }) => {
    const at = coordinates[0];
    if (!at) return [];
    const { kind, text, color } = overlay.extendData;
    const side = kind === "entry" ? 1 : -1;
    const tip = { x: at.x, y: at.y + 4 * side };
    return [
      {
        type: "polygon",
        attrs: { coordinates: [tip, { x: at.x - 5, y: at.y + 13 * side }, { x: at.x + 5, y: at.y + 13 * side }] },
        styles: { style: "fill", color },
        ignoreEvent: true,
      },
      {
        type: "text",
        attrs: { x: at.x, y: at.y + 15 * side, text, align: "center", baseline: kind === "entry" ? "top" : "bottom" },
        styles: { color: "#ffffff", backgroundColor: color, borderSize: 0, paddingLeft: 3, paddingRight: 3, paddingTop: 2 },
        ignoreEvent: true,
      },
    ];
  },
};

const fib: OverlayTemplate<FibData> = {
  name: "ks_fib",
  ...points2,
  createPointFigures: ({ overlay, coordinates, bounding }) => {
    const [a, b] = coordinates;
    const [from, to] = overlay.points;
    if (!a || !b || from?.value === undefined || to?.value === undefined) return [];
    const { levels, precision } = overlay.extendData;
    const lines: OverlayFigure[] = [{ type: "line", attrs: { coordinates: [a, b] }, styles: { style: "dashed" } }];
    for (const level of levels) {
      const y = b.y + (a.y - b.y) * level;
      const value = (to.value as number) + ((from.value as number) - (to.value as number)) * level;
      lines.push({ type: "line", attrs: { coordinates: [{ x: 0, y }, { x: bounding.width, y }] } });
      lines.push({
        type: "text",
        attrs: { x: bounding.width - 4, y, text: `${(level * 100).toFixed(1)}% ${value.toFixed(precision)}`, align: "right", baseline: "bottom" },
        ignoreEvent: true,
      });
    }
    return lines;
  },
};

const rect: OverlayTemplate = {
  name: "ks_rect",
  ...points2,
  createPointFigures: ({ coordinates }) => {
    const [a, b] = coordinates;
    if (!a || !b) return [];
    return {
      type: "rect",
      attrs: { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) },
    };
  },
};

const text: OverlayTemplate<TextData> = {
  name: "ks_text",
  totalStep: 2,
  needDefaultPointFigure: true,
  createPointFigures: ({ overlay, coordinates }) => {
    const at = coordinates[0];
    if (!at) return [];
    return { type: "text", attrs: { x: at.x + 6, y: at.y, text: overlay.extendData.text, align: "left", baseline: "middle" } };
  },
};

/** 三個錨點依序為進場、停利、停損；停利與停損共用右緣。 */
const position: OverlayTemplate<PositionData> = {
  name: "ks_position",
  totalStep: 4,
  needDefaultPointFigure: true,
  createPointFigures: ({ overlay, coordinates, bounding }) => {
    const [entry, target, stop] = coordinates;
    if (!entry) return [];
    const data = overlay.extendData;
    const end = target?.x ?? entry.x;
    const left = Math.min(entry.x, end);
    const width = Math.max(Math.abs(end - entry.x), 80);
    const zone = (to: number, color: string): OverlayFigure => ({
      type: "rect",
      attrs: { x: left, y: Math.min(entry.y, to), width, height: Math.abs(to - entry.y) },
      styles: { style: "fill", color: withAlpha(color, "2e"), borderSize: 0 },
    });
    // 靠近右緣時往左移，免得文字被價格軸裁掉；整個部位都在畫面外就不移
    const labelX = (content: string): number => {
      const start = left + 4;
      if (left >= bounding.width) return start;
      return Math.max(4, Math.min(start, bounding.width - utils.calcTextWidth(content) - 8));
    };
    const label = (y: number, content: string, above: boolean): OverlayFigure => ({
      type: "text",
      attrs: { x: labelX(content), y, text: content, align: "left", baseline: above ? "bottom" : "top" },
    });
    const figures: OverlayFigure[] = [
      { type: "line", attrs: { coordinates: [{ x: left, y: entry.y }, { x: left + width, y: entry.y }] } },
    ];
    const labels = data.labels(
      overlay.points.map((p) => ({ dataIndex: p.dataIndex ?? 0, value: p.value ?? 0 })),
    );
    figures.push(label(entry.y, labels.entry, true));
    if (target) figures.push(zone(target.y, data.profit), label(target.y, labels.target, target.y > entry.y));
    if (stop) {
      figures.push(zone(stop.y, data.loss), label(stop.y, labels.stop, stop.y > entry.y));
      figures.push(label(entry.y + 2, labels.ratio, false));
    }
    return figures;
  },
  performEventMoveForDrawing: ({ points, performPointIndex }) => {
    const shared = points[1];
    const stop = points[2];
    if (performPointIndex === 2 && shared && stop) copyTime(shared, stop);
  },
  performEventPressedMove: ({ points, performPointIndex }) => {
    const target = points[1];
    const stop = points[2];
    if (!target || !stop) return;
    if (performPointIndex === 1) copyTime(target, stop);
    if (performPointIndex === 2) copyTime(stop, target);
  },
};

function copyTime(from: { dataIndex?: number; timestamp?: number }, to: { dataIndex?: number; timestamp?: number }): void {
  if (from.dataIndex !== undefined) to.dataIndex = from.dataIndex;
  if (from.timestamp !== undefined) to.timestamp = from.timestamp;
  else delete to.timestamp;
}

let registered = false;
export function registerOverlays(): void {
  if (registered) return;
  registered = true;
  registerOverlay(fib);
  registerOverlay(rect);
  registerOverlay(text);
  registerOverlay(position);
  registerOverlay(marker);
}
