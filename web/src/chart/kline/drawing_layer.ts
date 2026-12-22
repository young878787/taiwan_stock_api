/**
 * 線條 ↔ overlay。正本（DrawingItem）在這裡；overlay 只是由正本推得的畫面物件，
 * 資料、復權模式或週期一變就整批重畫。
 */
import type { Chart, Overlay, OverlayCreate, OverlayEvent } from "klinecharts";

import type { DrawingItem } from "../../data";
import {
  createItem,
  DEFAULT_LEVELS,
  DEFAULT_QTY_LOTS,
  DEFAULT_TEXT,
  fromDisplay,
  isPosition,
  itemProblem,
  MAX_ITEMS,
  patchItem,
  pointCount,
  toDisplay,
  uuid,
  type AnchorContext,
  type DisplayPoint,
} from "../model/drawing/drawings";
import { positionLabels, summarizePosition } from "../model/drawing/position";
import type { ChartError, DrawingOptions, DrawingPatch, DrawingTool, PositionSummary, ThemeName } from "../port";
import { OVERLAY_NAMES, registerOverlays, type PositionData } from "./overlays";
import { overlayStyles, PALETTES } from "./theme";

export interface DrawingLayerHooks {
  /** 沒有 K 棒時為 null（線條暫不畫出）。 */
  context(): AnchorContext | null;
  theme(): ThemeName;
  onChange(): void;
  onSelect(id: string | null): void;
  onTool(tool: DrawingTool | null): void;
  onError(error: ChartError): void;
}

const displayPoints = (overlay: Pick<Overlay, "points">): DisplayPoint[] =>
  overlay.points.map((p) => ({ dataIndex: p.dataIndex ?? 0, value: p.value ?? 0 }));

const PRECISION = 2;
/** 線條的 overlay 群組：整批重畫只清這一組，不動進出場標記。 */
const GROUP = "ks_drawings";

export function createDrawingLayer(chart: Chart, hooks: DrawingLayerHooks) {
  registerOverlays();
  let items: DrawingItem[] = [];
  /** 畫上去的位置；拖動後用來判斷哪些點真的動了。 */
  const baselines = new Map<string, DisplayPoint[]>();
  let selected: string | null = null;
  /** 正在拖動的線；此時收到的外部更新先不動它的畫面，放開後以使用者的位置為準。 */
  let dragging: string | null = null;
  let progress: { id: string; tool: DrawingTool; options: DrawingOptions } | null = null;

  const find = (id: string) => items.find((item) => item.id === id);
  const overlayOf = (id: string) => chart.getOverlays({ id })[0];
  const fail = (message: string) => hooks.onError({ code: "drawing", message });

  /** 部位標籤依畫面上（含拖動中）的位置即時試算。 */
  const positionData = (tool: DrawingTool, qtyLots: number): PositionData => {
    const palette = PALETTES[hooks.theme()];
    return {
      profit: palette.up,
      loss: palette.down,
      labels(points) {
        const ctx = hooks.context();
        if (!ctx) return { entry: "", target: "", stop: "", ratio: "" };
        const [entry, target, stop] = fromDisplay(tool, points, null, null, ctx).map((p) => p.price_raw);
        const summary = summarizePosition(
          tool === "long_position" ? "long" : "short",
          entry ?? 0,
          target ?? entry ?? 0,
          stop ?? entry ?? 0,
          qtyLots,
        );
        return positionLabels(summary);
      },
    };
  };

  const extendData = (tool: DrawingTool, source: DrawingOptions | DrawingItem): unknown => {
    const item = "points" in source ? source : null;
    const options = item ? null : (source as DrawingOptions);
    if (tool === "text") return { text: item?.text ?? options?.text ?? DEFAULT_TEXT };
    if (tool === "fib_retracement") {
      return { levels: [...(item?.params?.levels ?? options?.levels ?? DEFAULT_LEVELS)], precision: PRECISION };
    }
    if (isPosition(tool)) return positionData(tool, item?.params?.qty_lots ?? options?.qtyLots ?? DEFAULT_QTY_LOTS);
    return undefined;
  };

  const events = {
    onSelected: ({ overlay }: OverlayEvent<unknown>) => select(overlay.id),
    onDeselected: ({ overlay }: OverlayEvent<unknown>) => {
      if (selected === overlay.id) select(null);
    },
    onPressedMoveStart: ({ overlay }: OverlayEvent<unknown>) => void (dragging = overlay.id),
    onPressedMoveEnd: ({ overlay }: OverlayEvent<unknown>) => {
      dragging = null;
      commitMove(overlay);
    },
    // 函式庫預設右鍵即刪除；刪除一律走 removeDrawing
    onRightClick: (event: OverlayEvent<unknown>) => event.preventDefault?.(),
  };

  const styleOf = (item: DrawingItem) => overlayStyles(item.style, hooks.theme(), item.id === selected);

  const render = (item: DrawingItem): void => {
    const ctx = hooks.context();
    baselines.delete(item.id);
    if (!ctx || itemProblem(item) !== null) return;
    chart.createOverlay({
      ...events,
      name: OVERLAY_NAMES[item.tool],
      id: item.id,
      groupId: GROUP,
      points: toDisplay(item.points, ctx),
      lock: item.locked ?? false,
      visible: item.visible ?? true,
      styles: styleOf(item),
      extendData: extendData(item.tool, item),
    } as OverlayCreate);
    const overlay = overlayOf(item.id);
    if (overlay) baselines.set(item.id, displayPoints(overlay));
  };

  const begin = (tool: DrawingTool, options: DrawingOptions): void => {
    const id = uuid();
    progress = { id, tool, options };
    chart.createOverlay({
      ...events,
      name: OVERLAY_NAMES[tool],
      id,
      groupId: GROUP,
      styles: overlayStyles(options.style, hooks.theme(), false),
      extendData: extendData(tool, options),
      onDrawEnd: ({ overlay }) => commitNew(overlay),
    } as OverlayCreate);
  };

  const cancel = (): void => {
    if (!progress) return;
    chart.removeOverlay({ id: progress.id });
    progress = null;
    hooks.onTool(null);
  };

  function commitNew(overlay: Overlay<unknown>): void {
    if (!progress || overlay.id !== progress.id) return;
    const { id, tool, options } = progress;
    const ctx = hooks.context();
    // 連按兩下會讓函式庫提早收尾：錨點不足就丟掉
    if (!ctx || overlay.points.length < pointCount(tool)) {
      cancel();
      return;
    }
    progress = null;
    const points = fromDisplay(tool, displayPoints(overlay).slice(0, pointCount(tool)), null, null, ctx);
    const item: DrawingItem = { ...createItem(tool, points, options, ctx.adjust), id };
    items.push(item);
    refresh(item);
    hooks.onTool(null);
    select(id);
    hooks.onChange();
  }

  /** 依正本把 overlay 移到定位（吸附後的值），不重建物件。 */
  function refresh(item: DrawingItem): void {
    const ctx = hooks.context();
    if (!ctx) return;
    chart.overrideOverlay({ id: item.id, points: toDisplay(item.points, ctx), styles: styleOf(item), ...events });
    const overlay = overlayOf(item.id);
    if (overlay) baselines.set(item.id, displayPoints(overlay));
  }

  function commitMove(overlay: Overlay<unknown>): void {
    const item = find(overlay.id);
    const ctx = hooks.context();
    const baseline = baselines.get(overlay.id);
    if (!item || !ctx || !baseline) return;
    const points = fromDisplay(item.tool, displayPoints(overlay), baseline, item.points, ctx);
    if (points.every((p, i) => p === item.points[i])) return;
    const next: DrawingItem = { ...item, points, updated_at: new Date().toISOString() };
    items[items.indexOf(item)] = next;
    refresh(next);
    hooks.onChange();
  }

  function select(id: string | null): void {
    const next = id !== null && find(id) ? id : null;
    if (next === selected) return;
    const previous = selected;
    selected = next;
    for (const changed of [previous, next]) {
      const item = changed === null ? undefined : find(changed);
      if (item) chart.overrideOverlay({ id: item.id, styles: styleOf(item) });
    }
    hooks.onSelect(selected);
  }

  return {
    items: (): readonly DrawingItem[] => items,
    selected: () => selected,
    activeTool: () => progress?.tool ?? null,
    /**
     * 整組換掉（載入、其他分頁的改動、復原）；不視為使用者改動。
     * 只重畫有變的線：進行中的繪圖與拖動不受影響。
     */
    setItems(next: readonly DrawingItem[]): void {
      const before = new Map(items.map((item) => [item.id, item]));
      items = [...next];
      for (const item of items) {
        const previous = before.get(item.id);
        before.delete(item.id);
        if (previous === item || item.id === dragging) continue;
        const problem = itemProblem(item);
        // 不合法的線條不畫，但保留在清單裡，存檔時才不會被默默刪掉
        if (problem) fail(`線條 ${item.id} 無法顯示：${problem}`);
        if (previous) chart.removeOverlay({ id: item.id });
        render(item);
      }
      for (const id of before.keys()) {
        chart.removeOverlay({ id });
        baselines.delete(id);
      }
      if (selected !== null && !find(selected)) {
        selected = null;
        hooks.onSelect(null);
      }
    },
    /** 資料、週期、復權或主題改變後整批重畫；繪製中的線條從頭開始。 */
    sync(): void {
      const pending = progress;
      progress = null;
      chart.removeOverlay({ groupId: GROUP });
      baselines.clear();
      items.forEach(render);
      if (pending) begin(pending.tool, pending.options);
    },
    start(tool: DrawingTool, options: DrawingOptions = {}): void {
      cancel();
      if (!hooks.context()) return fail("尚無 K 棒，無法繪圖");
      if (items.length >= MAX_ITEMS) return fail(`線條數已達上限 ${MAX_ITEMS}`);
      select(null);
      begin(tool, options);
      hooks.onTool(tool);
    },
    cancel,
    remove(id: string): boolean {
      if (!find(id)) return false;
      if (selected === id) select(null);
      items = items.filter((item) => item.id !== id);
      chart.removeOverlay({ id });
      baselines.delete(id);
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
      items[items.indexOf(item)] = next;
      chart.removeOverlay({ id });
      render(next);
      hooks.onChange();
      return true;
    },
    select,
    /** 目前畫在圖上的位置；沒畫出來時由正本推算。 */
    placed(item: DrawingItem): DisplayPoint[] {
      const overlay = overlayOf(item.id);
      const ctx = hooks.context();
      if (overlay) return displayPoints(overlay);
      return ctx ? toDisplay(item.points, ctx) : [];
    },
    summary(id: string): PositionSummary | null {
      const item = find(id);
      if (!item || !isPosition(item.tool) || itemProblem(item) !== null) return null;
      const [entry, target, stop] = item.points.map((p) => p.price_raw) as [number, number, number];
      const side = item.tool === "long_position" ? "long" : "short";
      return summarizePosition(side, entry, target, stop, item.params?.qty_lots ?? DEFAULT_QTY_LOTS);
    },
  };
}
