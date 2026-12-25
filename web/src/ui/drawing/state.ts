/**
 * 繪圖操作的狀態與動作：工具列、浮動列、設定面板、物件清單、右鍵選單、快捷鍵共用。
 * 線條內容一律經 ChartPort 修改（存檔、同步、復原都接在它的 onDrawingsChange 後面）。
 */
import { computed, effect, signal } from "@preact/signals";

import type { AdjustView, ContextTarget, DrawingPatch, DrawingTool, LayerMove, MagnetMode } from "../../chart";
import { createItem, MAX_ITEMS } from "../../chart/model/drawing/drawings";
import { pointTime } from "../../chart/model/intraday";
import { snapToTick } from "../../chart/model/ticks";
import type { DrawingItem, DrawingPoint } from "../../data";
import type { KeyAction } from "../state/keyboard";
import type { JsonStore } from "../state/session";
import type { ChartController } from "../workspace/controller";
import { moveToLayer } from "./layers";
import { loadPrefs, savePrefs, type DrawingPrefs, type FloatingName, type Spot, type ToolDefaults } from "./prefs";
import { firstTab, TRAITS, type SettingsTab } from "./tools";

type Chart = Pick<ChartController, "port" | "load" | "shown" | "tool" | "selected" | "drawings" | "toggleTool" | "select" | "patch">;

export interface DrawingUiDeps {
  chart: Chart;
  store: JsonStore;
  adjust: () => AdjustView;
  notify: (message: string) => void;
  /** 寫入系統剪貼簿；失敗時拒絕。 */
  writeClipboard: (text: string) => Promise<void>;
}

const FULL = `線條數已達上限 ${MAX_ITEMS} 條`;

export function createDrawingUi({ chart, store, adjust, notify, writeClipboard }: DrawingUiDeps) {
  const prefs = signal<DrawingPrefs>(loadPrefs(store));
  /** 全部鎖定、全部隱藏不記住：下次打開看不到線會以為線不見了。 */
  const lockedAll = signal(false);
  const hiddenAll = signal(false);
  const settings = signal<SettingsTab | null>(null);
  const context = signal<ContextTarget | null>(null);
  const help = signal(false);
  const clipboard = signal<DrawingItem | null>(null);

  const ready = computed(() => chart.load.value.kind === "ready" && chart.port.value !== null);
  const selectedItem = computed(() => chart.drawings.value.find((item) => item.id === chart.selected.value) ?? null);
  /** 垃圾桶會移除的線：鎖定的預設留著。 */
  const removable = computed(() => {
    const items = chart.drawings.value;
    if (prefs.value.removeLocked) return items;
    return lockedAll.value ? [] : items.filter((item) => !item.locked);
  });
  const find = (id: string) => chart.drawings.peek().find((item) => item.id === id);

  const update = (changes: Partial<DrawingPrefs>) => {
    prefs.value = { ...prefs.peek(), ...changes };
    savePrefs(store, prefs.peek());
  };
  const setDefaults = (tool: DrawingTool, value: ToolDefaults | undefined) => {
    const others = Object.entries(prefs.peek().defaults).filter(([name]) => name !== tool);
    update({ defaults: { ...Object.fromEntries(others), ...(value && { [tool]: value }) } });
  };
  const replace = (items: readonly DrawingItem[]) => chart.port.peek()?.replaceDrawings(items);
  const replaceOne = (id: string, change: (item: DrawingItem) => DrawingItem) =>
    replace(chart.drawings.peek().map((item) => (item.id === id ? { ...change(item), updated_at: new Date().toISOString() } : item)));

  // 圖表模組較晚載入，也可能重新掛載：每次換 port 都重新套用
  effect(() => chart.port.value?.setMagnet(prefs.value.magnet));
  effect(() => chart.port.value?.setContinuousDrawing(prefs.value.continuous));
  effect(() => chart.port.value?.setDrawingsLocked(lockedAll.value));
  effect(() => chart.port.value?.setDrawingsHidden(hiddenAll.value));
  effect(() => {
    const port = chart.port.value;
    if (!port) return;
    const offs = [
      port.onDrawingActivate((id) => openSettings(id)),
      port.onContextMenu((target) => {
        if (target.drawingId) chart.select(target.drawingId);
        context.value = target;
      }),
    ];
    return () => offs.forEach((off) => off());
  });
  effect(() => {
    if (chart.selected.value === null) settings.value = null;
  });
  effect(() => {
    if (!ready.value) context.value = null;
  });

  // 剛放好的文字直接進入編輯
  let drawing: DrawingTool | null = null;
  let known = new Set<string>();
  effect(() => {
    if (chart.tool.value) drawing = chart.tool.value;
  });
  effect(() => {
    const items = chart.drawings.value;
    const placed = items.find((item) => item.id === chart.selected.peek());
    if (placed && !known.has(placed.id) && placed.tool === drawing && TRAITS[placed.tool].content === "text") settings.value = "content";
    known = new Set(items.map((item) => item.id));
    drawing = chart.tool.peek();
  });

  const pick = (tool: DrawingTool, group?: string) => {
    if (!ready.peek()) return;
    if (group !== undefined && prefs.peek().chosen[group] !== tool) update({ chosen: { ...prefs.peek().chosen, [group]: tool } });
    // 隱藏時畫了也看不到
    hiddenAll.value = false;
    chart.toggleTool(tool, prefs.peek().defaults[tool]);
  };
  const cursor = () => {
    if (chart.tool.peek() !== null) chart.port.peek()?.cancelDrawing();
  };

  const edit = (id: string, patch: DrawingPatch) => {
    const item = find(id);
    if (!item) return;
    chart.patch(id, patch);
    const { style, levels, qtyLots, extendLeft, extendRight, middleLine } = patch;
    const remembered = { levels, qtyLots, extendLeft, extendRight, middleLine };
    const given = Object.entries(remembered).filter(([, value]) => value !== undefined);
    if (!style && given.length === 0) return;
    const before = prefs.peek().defaults[item.tool];
    setDefaults(item.tool, { ...before, ...Object.fromEntries(given), style: { ...before?.style, ...style } });
  };

  function openSettings(id: string, tab?: SettingsTab): void {
    const item = find(id);
    if (!item) return;
    chart.select(id);
    settings.value = tab ?? firstTab(item.tool);
  }

  const insert = (item: DrawingItem) => {
    const id = chart.port.peek()?.insertCopy(item) ?? null;
    if (id === null) notify(chart.drawings.peek().length >= MAX_ITEMS ? FULL : "無法貼上這條線");
    else chart.select(id);
  };
  const copy = (id: string) => {
    clipboard.value = find(id) ?? clipboard.peek();
  };
  const paste = () => {
    if (ready.peek() && clipboard.peek()) insert(clipboard.peek() as DrawingItem);
  };
  const toggleHiddenAll = () => {
    hiddenAll.value = !hiddenAll.peek();
  };

  /** 右鍵處的價格，吸附到升降單位。 */
  const priceAt = ({ priceRaw, date }: ContextTarget): number | null => {
    const rule = chart.shown.peek()?.meta.tick_rule;
    return priceRaw === null || date === null || !rule ? null : snapToTick(priceRaw, rule, date);
  };

  return {
    prefs,
    ready,
    selectedItem,
    removable,
    lockedAll,
    hiddenAll,
    settings,
    context,
    help,
    clipboard,

    pick,
    cursor,
    edit,
    openSettings,
    closeSettings: () => {
      settings.value = null;
    },
    copy,
    paste,
    priceAt,
    toggleHiddenAll,
    toggleLockedAll: () => {
      lockedAll.value = !lockedAll.peek();
    },
    toggleFavorite(tool: DrawingTool): void {
      const { favorites } = prefs.peek();
      const added = !favorites.includes(tool);
      update({ favorites: added ? [...favorites, tool] : favorites.filter((t) => t !== tool), ...(added && { favoritesClosed: false }) });
    },
    toggleFavoritesBar: () => update({ favoritesClosed: !prefs.peek().favoritesClosed }),
    toggleMagnet: () => update({ magnet: prefs.peek().magnet === "off" ? prefs.peek().magnetKind : "off" }),
    setMagnet: (magnet: MagnetMode) => update({ magnet, ...(magnet !== "off" && { magnetKind: magnet }) }),
    toggleRemoveLocked: () => update({ removeLocked: !prefs.peek().removeLocked }),
    toggleContinuous: () => update({ continuous: !prefs.peek().continuous }),
    moveFloating: (name: FloatingName, spot: Spot) => update({ spots: { ...prefs.peek().spots, [name]: spot } }),

    duplicate(id: string): void {
      const item = find(id);
      if (item) insert(item);
    },
    /** 隱藏後取消選取：留著選取框與樣式列沒有意義，要找回來用物件清單。 */
    setVisible(id: string, visible: boolean): void {
      chart.patch(id, { visible });
      if (!visible && chart.selected.peek() === id) chart.select(null);
    },
    reorder: (id: string, move: LayerMove) => chart.port.peek()?.reorderDrawing(id, move),
    moveToLayer(id: string, index: number): void {
      const items = chart.drawings.peek();
      const next = moveToLayer(items, id, index);
      if (next !== items) replace(next);
    },
    remove: (id: string) => chart.port.peek()?.removeDrawing(id),
    /** 移除 removable 的線，合成一步復原。 */
    removeAll(): void {
      const gone = new Set(removable.peek());
      if (ready.peek() && gone.size > 0) replace(chart.drawings.peek().filter((item) => !gone.has(item)));
    },
    setPoints: (id: string, points: DrawingPoint[]) => replaceOne(id, (item) => ({ ...item, points })),
    /** 回到預設樣式；這個工具之後的新線也一樣。 */
    resetStyle(id: string): void {
      const item = find(id);
      if (!item) return;
      const { levels, qtyLots } = prefs.peek().defaults[item.tool] ?? {};
      setDefaults(item.tool, levels || qtyLots ? { ...(levels && { levels }), ...(qtyLots && { qtyLots }) } : undefined);
      replaceOne(id, (current) => {
        const next = { ...current };
        delete next.style;
        if (current.params) {
          // 比例與張數是內容，不是樣式
          const { levels: ratios, qty_lots: lots } = current.params;
          next.params = { ...(ratios && { levels: ratios }), ...(lots !== undefined && { qty_lots: lots }) };
        }
        return next;
      });
    },

    drawHorizontalAt(target: ContextTarget): void {
      const price = priceAt(target);
      if (price === null || target.date === null) return;
      const items = chart.drawings.peek();
      if (items.length >= MAX_ITEMS) return notify(FULL);
      const tool = "horizontal_line";
      const item = createItem(tool, [{ ...pointTime(target.date), price_raw: price }], prefs.peek().defaults[tool] ?? {}, adjust());
      hiddenAll.value = false;
      replace([...items, item]);
      chart.select(item.id);
    },
    copyPrice(target: ContextTarget): void {
      const price = priceAt(target);
      if (price === null) return;
      writeClipboard(String(price)).then(
        () => notify(`已複製價格 ${price}`),
        () => notify(`瀏覽器不允許寫入剪貼簿，價格為 ${price}`),
      );
    },
    /** 每根 K 棒回到預設寬度，並回到最新一根。width＝圖表區寬度。 */
    resetZoom(width: number): void {
      const port = chart.port.peek();
      const bars = port?.getBars() ?? [];
      const first = bars[Math.max(0, bars.length - Math.round(width / DEFAULT_BAR_PX))];
      if (first) port?.showSince(first.date);
    },

    /** 處理繪圖相關的快捷鍵；沒有做事時回傳 false，交還給瀏覽器。 */
    key(action: KeyAction): boolean {
      if (action.startsWith("tool:")) pick(action.slice(5) as DrawingTool);
      else if (action === "copy") {
        const id = chart.selected.peek();
        if (id === null) return false;
        copy(id);
      } else if (action === "paste") {
        if (clipboard.peek() === null) return false;
        paste();
      } else if (action === "hide-all") toggleHiddenAll();
      else if (action === "help") help.value = true;
      else return false;
      return true;
    },
    /** Esc：先關浮層；沒有浮層可關時回傳 false。 */
    escape(): boolean {
      if (context.peek()) context.value = null;
      else if (settings.peek()) settings.value = null;
      else return false;
      return true;
    },
  };
}

/** 圖表第一次打開時的每根寬度。 */
const DEFAULT_BAR_PX = 10;

export type DrawingUi = ReturnType<typeof createDrawingUi>;
