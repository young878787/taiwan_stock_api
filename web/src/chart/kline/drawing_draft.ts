/** 進行中的繪圖：放錨點、預覽、手繪收點；完成時產生正本線條。 */
import type { DrawingItem, DrawingPoint } from "../../data";
import { createItem, fromDisplay, toDisplay, type AnchorContext, type DisplayPoint } from "../model/drawing/drawings";
import { defaultPosition, samePlace, snapPoint } from "../model/drawing/edit";
import { simplifyTo, type Frame, type Pixel } from "../model/drawing/geometry";
import { isFreehand, isPosition, MAX_POINTS, placements, TOOLS } from "../model/drawing/tools";
import type { ChartBar, DrawingOptions, DrawingTool, MagnetMode } from "../port";
import type { DrawnItem } from "./drawing_canvas";

/** 事件當下的修飾鍵。 */
export interface Modifiers {
  shift: boolean;
  /** Ctrl 或 ⌘。 */
  invert: boolean;
}

export interface DraftEnv {
  context(): AnchorContext | null;
  frame(): Frame | null;
  bars(): readonly ChartBar[];
  magnet(mods: Modifiers): MagnetMode;
  /** 該價位一檔的顯示價差。 */
  gap(value: number, dataIndex: number): number;
}

/** 手繪簡化的容許誤差（像素）：肉眼看不出差別。 */
const TOLERANCE = 0.6;
/** 離前一個錨點這麼近視為同一點（連點兩下不會多放一個）。 */
const SAME_POINT = 4;

export function createDraft(tool: DrawingTool, options: DrawingOptions, env: DraftEnv) {
  const needed = placements(tool);
  const freehand = isFreehand(tool);
  const base = createItem(tool, [], options, env.context()?.adjust ?? "none");
  let anchors: DisplayPoint[] = [];
  /** 錨點的正本：放置途中補進歷史資料時，由此重算位置。 */
  let stored: DrawingPoint[] = [];
  let cursor: DisplayPoint | null = null;
  let strokePixels: Pixel[] = [];
  let live: DrawnItem | null = null;

  const store = (points: readonly DisplayPoint[]): DrawingPoint[] => {
    const ctx = env.context();
    return ctx ? fromDisplay(tool, points, null, null, ctx) : [];
  };

  /** 部位只點一下：其餘兩點由近期波動推得。 */
  const expand = (points: DisplayPoint[]): DisplayPoint[] => {
    const frame = env.frame();
    const [entry] = points;
    if (!isPosition(tool) || !entry || !frame) return points;
    return defaultPosition(tool, entry, env.bars(), frame, env.gap(entry.value, entry.dataIndex));
  };

  const update = (): void => {
    const ctx = env.context();
    const points = expand(cursor ? [...anchors, cursor] : anchors);
    if (!ctx || points.length === 0) {
      live = null;
    } else if (freehand) {
      live = { item: base, points };
    } else {
      const item: DrawingItem = { ...base, points: store(points) as DrawingItem["points"] };
      live = { item, points: toDisplay(item.points, ctx, tool) };
    }
  };

  const snap = (at: Pixel, mods: Modifiers): DisplayPoint | null => {
    const frame = env.frame();
    if (!frame) return null;
    const anchor = mods.shift ? anchors[anchors.length - 1] : undefined;
    return snapPoint(at, frame, { mode: env.magnet(mods), bars: env.bars(), anchor, diagonal: TOOLS[tool].box ?? false });
  };

  return {
    tool,
    options,
    id: base.id,
    /** 要放幾個錨點；null＝由使用者結束。 */
    needed,
    freehand,
    drawn: () => live,
    placed: () => anchors.length,
    preview(at: Pixel, mods: Modifiers): void {
      if (freehand) return;
      cursor = snap(at, mods);
      update();
    },
    /** 放一個錨點；放齊時回傳 true。 */
    place(at: Pixel, mods: Modifiers): boolean {
      const frame = env.frame();
      const point = snap(at, mods);
      if (!frame || !point) return false;
      const last = anchors[anchors.length - 1];
      if (last && samePlace(last, point, frame, SAME_POINT)) return false;
      anchors = [...anchors, point];
      stored = store(anchors);
      cursor = null;
      update();
      return anchors.length === (needed ?? MAX_POINTS);
    },
    /** 手繪：加入游標經過的位置。 */
    stroke(at: readonly Pixel[]): void {
      const frame = env.frame();
      if (!frame) return;
      strokePixels.push(...at);
      anchors = anchors.concat(at.map((p) => ({ dataIndex: frame.indexAt(p.x), value: frame.valueAt(p.y) })));
      update();
    },
    clearStroke(): void {
      strokePixels = [];
      anchors = [];
      stored = [];
      update();
    },
    /** 資料變了：錨點依正本重算位置。 */
    resync(): void {
      const ctx = env.context();
      cursor = null;
      if (freehand || !ctx) this.clearStroke();
      else anchors = toDisplay(stored, ctx, tool);
      update();
    },
    /** 完成的線條；錨點不足時為 null。 */
    finish(): DrawingItem | null {
      const ctx = env.context();
      const frame = env.frame();
      if (!ctx || !frame) return null;
      let points = expand(anchors);
      if (freehand) {
        points = simplifyTo(strokePixels, TOLERANCE, MAX_POINTS).map((p) => ({ dataIndex: frame.indexAt(p.x), value: frame.valueAt(p.y) }));
      }
      if (points.length < (TOOLS[tool].points ?? 2)) return null;
      return { ...createItem(tool, fromDisplay(tool, points, null, null, ctx) as DrawingItem["points"], options, ctx.adjust), id: base.id };
    },
  };
}

export type Draft = ReturnType<typeof createDraft>;
