/**
 * 線條圖層：正本（DrawingItem）、選取、拖動、圖層順序與共通開關。
 * 畫面上的位置一律由正本推得；資料、復權模式或週期一變就重算，正本不動。
 */
import type { Chart } from "klinecharts";

import type { DrawingItem } from "../../data";
import {
  DEFAULT_QTY_LOTS,
  displayPrice,
  fromDisplay,
  itemProblem,
  MAX_ITEMS,
  patchItem,
  rawPrice,
  toDisplay,
  uuid,
  type AnchorContext,
  type DisplayPoint,
} from "../model/drawing/drawings";
import { dragHandle, magnet, shiftAnchor, snapPoint, translate } from "../model/drawing/edit";
import type { Pixel } from "../model/drawing/geometry";
import { reorder, sortByLayer } from "../model/drawing/order";
import { summarizePosition } from "../model/drawing/position";
import { isPosition, TOOLS } from "../model/drawing/tools";
import { tickSize } from "../model/ticks";
import type {
  ChartError,
  ContextTarget,
  DrawingOptions,
  DrawingPatch,
  DrawingTool,
  LayerMove,
  MagnetMode,
  PositionSummary,
  PriceScale,
} from "../port";
import { createDrawingCanvas, type DrawnItem } from "./drawing_canvas";
import { createDraft, type Draft, type Modifiers } from "./drawing_draft";
import { attachInput, type Hit } from "./drawing_input";
import type { SceneData } from "./overlays/common";
import { clearTextWidths } from "./overlays/paint";
import { BODY, hitHandle, hitShape, type Scene } from "./overlays/shapes";

export interface DrawingLayerHooks {
  /** 沒有 K 棒時為 null（線條暫不畫出）。 */
  data(): SceneData | null;
  scale(): PriceScale;
  onChange(): void;
  onSelect(id: string | null): void;
  onTool(tool: DrawingTool | null): void;
  onActivate(id: string): void;
  onContextMenu(target: ContextTarget): void;
  onError(error: ChartError): void;
}

/** 貼上時錯開的距離（像素）。 */
const COPY_SHIFT = 20;

interface Drag {
  id: string;
  handle: string;
  from: Pixel;
  base: DrawnItem;
  live: DrawnItem;
}

export function createDrawingLayer(chart: Chart, container: HTMLElement, hooks: DrawingLayerHooks) {
  let items: DrawingItem[] = [];
  let selected: string | null = null;
  let hovered: string | null = null;
  let draft: Draft | null = null;
  /** 正在拖動的線；此時收到的外部更新先不動它的畫面，放開後以使用者的位置為準。 */
  let drag: Drag | null = null;
  let magnetMode: MagnetMode = "off";
  let continuous = false;
  let allLocked = false;
  let allHidden = false;

  /** 線條 → 畫面位置；正本物件不變就沿用（換算要查日期，不能每個影格重算）。 */
  let placements = new Map<DrawingItem, DrawnItem>();
  /** 由下到上、可見的線；線條有變時清掉。 */
  let stack: DrawingItem[] | null = null;
  let data: SceneData | null | undefined;

  const sceneData = (): SceneData | null => (data === undefined ? (data = hooks.data()) : data);
  const context = (): AnchorContext | null => sceneData()?.anchor ?? null;
  const bars = () => sceneData()?.bars ?? [];
  const find = (id: string) => items.find((item) => item.id === id);
  const fail = (message: string) => hooks.onError({ code: "drawing", message });
  const isLocked = (item: DrawingItem): boolean => allLocked || (item.locked ?? false);

  const drawnOf = (item: DrawingItem, ctx: AnchorContext): DrawnItem => {
    let drawn = placements.get(item);
    if (!drawn) placements.set(item, (drawn = { item, points: toDisplay(item.points, ctx, item.tool) }));
    return drawn;
  };

  const canvas = createDrawingCanvas(chart, {
    drawn: () => {
      const ctx = context();
      if (!ctx) return [];
      stack ??= allHidden ? [] : sortByLayer(items.filter((item) => (item.visible ?? true) && itemProblem(item) === null));
      const list = stack.map((item) => (drag?.id === item.id ? drag.live : drawnOf(item, ctx)));
      const pending = draft?.drawn();
      return pending ? [...list, pending] : list;
    },
    data: sceneData,
    scale: hooks.scale,
    active: (id) => (id === selected || id === draft?.id ? "selected" : id === hovered ? "hovered" : null),
    locked: isLocked,
  });
  canvas.mount();

  const changed = (): void => {
    stack = null;
    canvas.invalidate();
  };
  const replace = (next: DrawingItem): void => {
    items = items.map((item) => {
      if (item.id !== next.id) return item;
      placements.delete(item);
      return next;
    });
  };

  const env = {
    context,
    bars,
    frame: canvas.frame,
    /** 按住 Ctrl／⌘ 時反轉。 */
    magnet: ({ invert }: Modifiers): MagnetMode => (!invert ? magnetMode : magnetMode === "off" ? "strong" : "off"),
    gap(value: number, dataIndex: number): number {
      const ctx = context();
      if (!ctx) return 0;
      const time = ctx.timeline.dateAt(dataIndex);
      const raw = rawPrice(value, time, ctx);
      return displayPrice(tickSize(raw, ctx.tickRule, time), time, ctx);
    },
  };

  const hitScene = (item: DrawingItem, scene: Scene, at: Pixel): Hit | null => {
    const draggable = !isLocked(item);
    const handle = draggable ? hitHandle(scene, at) : null;
    if (handle) return { id: item.id, handle: handle.key, cursor: handle.cursor, draggable };
    return scene.shapes.some((shape) => hitShape(shape, at)) ? { id: item.id, handle: null, cursor: "pointer", draggable } : null;
  };

  /** 選取中的線優先（把手可能被別的線蓋住），其餘由上到下。 */
  const hit = (at: Pixel): Hit | null => {
    const drawn = canvas.layout()?.drawn.filter(({ entry }) => entry.item.id !== draft?.id) ?? [];
    const active = drawn.find(({ entry }) => entry.item.id === selected);
    for (const { entry, scene } of [...drawn, ...(active ? [active] : [])].reverse()) {
      const found = hitScene(entry.item, scene, at);
      if (found) return found;
    }
    return null;
  };

  const dragTo = (current: Drag, at: Pixel, mods: Modifiers): DisplayPoint[] | null => {
    const frame = canvas.frame();
    if (!frame) return null;
    const { handle, from, base } = current;
    const { tool } = base.item;
    let [dx, dy] = [at.x - from.x, at.y - from.y];
    const mode = env.magnet(mods);
    if (handle !== BODY) {
      const anchor = mods.shift ? shiftAnchor(tool, base.points, handle) : undefined;
      const to = snapPoint(at, frame, { mode, bars: bars(), anchor, diagonal: TOOLS[tool].box ?? false });
      const entry = base.points[0] as DisplayPoint;
      return dragHandle(tool, base.points, handle, to, frame, env.gap(entry.value, entry.dataIndex));
    }
    if (mods.shift) [dx, dy] = Math.abs(dx) >= Math.abs(dy) ? [dx, 0] : [0, dy];
    const moved = translate(tool, base.points, dx, dy, frame);
    // 水平線沒有端點可對，拖線身就吸附到游標所在那根
    if (tool !== "horizontal_line" || mode === "off") return moved;
    return moved.map((p) => ({ ...p, value: magnet(p.value, bars()[Math.round(frame.indexAt(at.x))], mode, frame) }));
  };

  function dragMove(at: Pixel, mods: Modifiers): void {
    const ctx = context();
    const points = drag && dragTo(drag, at, mods);
    if (!drag || !ctx || !points) return;
    const { item, points: baseline } = drag.base;
    const next = { ...item, points: fromDisplay(item.tool, points, baseline, item.points, ctx) as DrawingItem["points"] };
    drag.live = { item: next, points: toDisplay(next.points, ctx, item.tool) };
    canvas.invalidate();
  }

  function dragEnd(commit: boolean): void {
    if (!drag) return;
    const { id, base, live } = drag;
    drag = null;
    const item = find(id);
    if (commit && item && live.item.points.some((p, i) => p !== base.item.points[i])) {
      // 拖動期間樣式可能在別處改過：只帶入位置
      replace({ ...item, points: live.item.points, updated_at: new Date().toISOString() });
      changed();
      hooks.onChange();
    }
    canvas.invalidate();
  }

  const begin = (tool: DrawingTool, options: DrawingOptions): void => {
    draft = createDraft(tool, options, env);
  };

  const cancel = (): void => {
    if (!draft) return;
    draft = null;
    canvas.invalidate();
    hooks.onTool(null);
  };

  function complete(): void {
    if (!draft) return;
    const item = draft.finish();
    const { tool, options } = draft;
    if (!item) return cancel();
    draft = null;
    items.push(item);
    const again = continuous && items.length < MAX_ITEMS;
    if (again) begin(tool, options);
    else hooks.onTool(null);
    changed();
    if (!again) select(item.id);
    hooks.onChange();
  }

  function select(id: string | null): void {
    const next = id !== null && find(id) ? id : null;
    if (next === selected) return;
    selected = next;
    canvas.invalidate();
    hooks.onSelect(selected);
  }

  const detach = attachInput(container, {
    main: canvas.main,
    root: () => chart.getDom(),
    draft: () => draft,
    hit,
    hover(id) {
      if (id === hovered) return;
      hovered = id;
      canvas.invalidate();
    },
    select,
    dragStart(target, from) {
      const item = find(target.id);
      const ctx = context();
      if (!item || !ctx) return;
      const base = drawnOf(item, ctx);
      drag = { id: item.id, handle: target.handle ?? BODY, from, base, live: base };
    },
    dragMove,
    dragEnd,
    drafted: canvas.invalidate,
    complete,
    cancel,
    activate: hooks.onActivate,
    menu(client, at, target) {
      const ctx = context();
      const frame = canvas.frame();
      const date = at && ctx && frame ? ctx.timeline.dateAt(Math.round(frame.indexAt(at.x))) : null;
      const priceRaw = at && ctx && frame && date ? rawPrice(frame.valueAt(at.y), date, ctx) : null;
      hooks.onContextMenu({ ...client, drawingId: target?.id ?? null, priceRaw, date });
    },
  });

  /** 套用整組內容並重畫；已不存在的選取與拖動一併取消。 */
  const adopt = (next: DrawingItem[]): void => {
    items = next;
    const kept = new Set(next);
    for (const item of placements.keys()) if (!kept.has(item)) placements.delete(item);
    if (drag && !find(drag.id)) drag = null;
    if (hovered !== null && !find(hovered)) hovered = null;
    changed();
    if (selected !== null && !find(selected)) {
      selected = null;
      hooks.onSelect(null);
    }
  };

  return {
    items: (): readonly DrawingItem[] => items,
    selected: () => selected,
    activeTool: () => draft?.tool ?? null,
    /**
     * 整組換掉（載入、其他分頁的改動、復原）；不視為使用者改動。
     * 進行中的繪圖與拖動不受影響。
     */
    setItems(next: readonly DrawingItem[]): void {
      const before = new Set(items);
      adopt([...next]);
      for (const item of items) {
        const problem = before.has(item) ? null : itemProblem(item);
        // 不合法的線條不畫，但保留在清單裡，存檔時才不會被默默刪掉
        if (problem) fail(`線條 ${item.id} 無法顯示：${problem}`);
      }
    },
    /** 資料、週期、復權、主題或字型改變：全部重算；繪製中的線條依正本重新定位。 */
    sync(): void {
      data = undefined;
      placements = new Map();
      if (drag) drag = null;
      clearTextWidths();
      draft?.resync();
      canvas.reset();
    },
    /** 最後一根往後走、歷史沒變：圖形重算，進行中的繪圖與拖動不受影響。 */
    advance(): void {
      data = undefined;
      placements = new Map();
      canvas.reset();
    },
    start(tool: DrawingTool, options: DrawingOptions = {}): void {
      cancel();
      const ctx = context();
      if (!ctx) return fail("尚無 K 棒，無法繪圖");
      if (items.length >= MAX_ITEMS) return fail(`線條數已達上限 ${MAX_ITEMS}`);
      if (tool === "limit_price" && ctx.tickRule !== "stock") return fail("漲跌停價線只支援股票；ETF 等的漲跌幅限制可能不同");
      select(null);
      begin(tool, options);
      hooks.onTool(tool);
    },
    cancel,
    remove(id: string): boolean {
      if (!find(id)) return false;
      if (selected === id) select(null);
      adopt(items.filter((item) => item.id !== id));
      hooks.onChange();
      return true;
    },
    patch(id: string, patch: DrawingPatch): boolean {
      const item = find(id);
      if (!item) return false;
      const next = patchItem(item, patch);
      const problem = itemProblem(next);
      if (problem) {
        fail(problem);
        return false;
      }
      replace(next);
      changed();
      hooks.onChange();
      return true;
    },
    insertCopy(source: DrawingItem): string | null {
      const ctx = context();
      const frame = canvas.frame();
      const problem = itemProblem(source);
      if (!ctx || !frame || problem) return null;
      if (items.length >= MAX_ITEMS) {
        fail(`線條數已達上限 ${MAX_ITEMS}`);
        return null;
      }
      const placed = toDisplay(source.points, ctx, source.tool);
      // 縮得很小時一根不到 1px，仍至少錯開 20px；放得很大時至少錯開一根
      const shifted = translate(source.tool, placed, Math.max(COPY_SHIFT, frame.barSpace), COPY_SHIFT, frame);
      const { tool, style, text, params } = source;
      const top = sortByLayer(items).at(-1)?.z ?? 0;
      // 鎖定、隱藏與圖層不跟著複製：新的一條一律看得到、可以拖、放在最上面
      const copy: DrawingItem = {
        tool,
        ...(style && { style }),
        ...(text !== undefined && { text }),
        ...(params && { params }),
        ...(top > 0 && { z: top }),
        id: uuid(),
        points: fromDisplay(source.tool, shifted, null, null, ctx) as DrawingItem["points"],
        created_mode: ctx.adjust === "forward" ? "forward" : "raw",
        created_at: new Date().toISOString(),
      };
      items.push(copy);
      changed();
      select(copy.id);
      hooks.onChange();
      return copy.id;
    },
    reorder(id: string, move: LayerMove): void {
      const changes = reorder(items, id, move);
      if (changes.size === 0) return;
      const now = new Date().toISOString();
      for (const [changedId, z] of changes) replace({ ...(find(changedId) as DrawingItem), z, updated_at: now });
      changed();
      hooks.onChange();
    },
    select,
    setMagnet: (mode: MagnetMode) => void (magnetMode = mode),
    setContinuous: (on: boolean) => void (continuous = on),
    setLocked(on: boolean): void {
      allLocked = on;
      canvas.invalidate();
    },
    setHidden(on: boolean): void {
      allHidden = on;
      if (on) select(null);
      changed();
    },
    /** 目前畫在圖上的位置。 */
    placed(item: DrawingItem): readonly DisplayPoint[] {
      const ctx = context();
      if (!ctx) return [];
      return (drag?.id === item.id ? drag.live : drawnOf(item, ctx)).points;
    },
    summary(id: string): PositionSummary | null {
      const item = find(id);
      if (!item || !isPosition(item.tool) || itemProblem(item) !== null) return null;
      const [entry, target, stop] = item.points.map((p) => p.price_raw) as [number, number, number];
      const side = item.tool === "long_position" ? "long" : "short";
      return summarizePosition(side, entry, target, stop, item.params?.qty_lots ?? DEFAULT_QTY_LOTS);
    },
    dispose: detach,
  };
}
