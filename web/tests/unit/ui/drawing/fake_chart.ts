/** 假的圖表：只實作繪圖操作會用到的介面，記錄呼叫並維護線條清單。 */
import { signal } from "@preact/signals";

import type { ChartBar, ChartPort, ContextTarget, DrawingOptions, DrawingPatch, DrawingTool, LayerMove, MagnetMode } from "../../../../src/chart";
import { createItem, patchItem } from "../../../../src/chart/model/drawing/drawings";
import { createLocalJson, type DrawingItem, type DrawingPoint, type StorageSource } from "../../../../src/data";
import { createDrawingUi } from "../../../../src/ui/drawing/state";
import type { LoadState, Shown } from "../../../../src/ui/workspace/controller";
import { fakePreferences } from "../../account/fake_preferences";

export const POINTS: DrawingPoint[] = [
  { time: "2026-01-05", price_raw: 100 },
  { time: "2026-01-09", price_raw: 110 },
];

export const line = (patch: Partial<DrawingItem> = {}, tool: DrawingTool = "trend_line"): DrawingItem => ({
  ...createItem(tool, POINTS, {}, "none"),
  ...patch,
});

export function memory(initial: Record<string, string> = {}) {
  const map = new Map(Object.entries(initial));
  const source: StorageSource = () => ({
    getItem: (k) => map.get(k) ?? null,
    setItem: (k, v) => void map.set(k, v),
    removeItem: (k) => void map.delete(k),
  });
  return { map, source };
}

export function setup(source: StorageSource = memory().source) {
  const drawings = signal<readonly DrawingItem[]>([]);
  const selected = signal<string | null>(null);
  const tool = signal<DrawingTool | null>(null);
  const load = signal<LoadState>({ kind: "ready" });
  const log = {
    magnet: [] as MagnetMode[],
    continuous: [] as boolean[],
    locked: [] as boolean[],
    hidden: [] as boolean[],
    started: [] as [DrawingTool, DrawingOptions | undefined][],
    moves: [] as [string, LayerMove][],
    since: [] as string[],
    notices: [] as string[],
    clipboard: [] as string[],
    /** onDrawingsChange 的次數＝復原的步數。 */
    changes: 0,
  };
  let activate: (id: string) => void = () => {};
  let menu: (target: ContextTarget) => void = () => {};
  const change = (items: readonly DrawingItem[]) => {
    log.changes++;
    drawings.value = items;
  };
  const select = (id: string | null) => {
    selected.value = drawings.value.some((item) => item.id === id) ? id : null;
  };
  const patch = (id: string, value: DrawingPatch) => {
    change(drawings.value.map((item) => (item.id === id ? patchItem(item, value) : item)));
    return true;
  };
  const fake: Partial<ChartPort> = {
    setMagnet: (mode) => void log.magnet.push(mode),
    setContinuousDrawing: (on) => void log.continuous.push(on),
    setDrawingsLocked: (on) => void log.locked.push(on),
    setDrawingsHidden: (on) => void log.hidden.push(on),
    cancelDrawing: () => void (tool.value = null),
    replaceDrawings(items) {
      change(items);
      if (!items.some((item) => item.id === selected.value)) selected.value = null;
    },
    removeDrawing(id) {
      if (selected.value === id) selected.value = null;
      change(drawings.value.filter((item) => item.id !== id));
      return true;
    },
    insertCopy(item) {
      const copy = { ...item, id: crypto.randomUUID() };
      change([...drawings.value, copy]);
      return copy.id;
    },
    reorderDrawing: (id, move) => void log.moves.push([id, move]),
    getBars: () => Array.from({ length: 300 }, (_, i) => ({ date: `d${i}` }) as ChartBar),
    showSince: (from) => void log.since.push(from),
    onDrawingActivate: (listener) => ((activate = listener), () => {}),
    onContextMenu: (listener) => ((menu = listener), () => {}),
  };
  const port = signal<ChartPort | null>(fake as ChartPort);
  const ui = createDrawingUi({
    chart: {
      port,
      load,
      shown: signal({ meta: { tick_rule: "stock" } } as Shown),
      tool,
      selected,
      drawings,
      select,
      patch,
      toggleTool(next, options) {
        tool.value = tool.value === next ? null : next;
        if (tool.value) log.started.push([next, options]);
      },
    },
    store: fakePreferences({ store: createLocalJson(source) }).preferences,
    adjust: () => "none",
    notify: (message) => void log.notices.push(message),
    writeClipboard: async (text) => void log.clipboard.push(text),
  });
  return {
    ui,
    log,
    drawings,
    selected,
    tool,
    load,
    port,
    fake: fake as ChartPort,
    activate: (id: string) => activate(id),
    menu: (target: ContextTarget) => menu(target),
    /** 使用者在圖上點完：順序同 drawing_layer 的 commitNew（工具 → 選取 → 清單）。 */
    finish(item: DrawingItem) {
      tool.value = null;
      selected.value = item.id;
      change([...drawings.value, item]);
    },
  };
}
