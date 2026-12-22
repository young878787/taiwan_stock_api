/**
 * 線條存檔：以 data 層的 get/putDrawings 存取。
 *
 * - 改動後 debounce 自動存；flush() 立即送出。
 * - 失敗保留在記憶體並發事件，下次改動或 flush 再送。
 * - 伺服器內容還沒讀到之前不 PUT（整組覆寫會刪掉舊線條）：讀到後與本地改動依 id 合併再存。
 */
import type { ApiClient, DrawingSet } from "../../data";
import type { ChartPort, Unsubscribe } from "../port";

export type DrawingApi = Pick<ApiClient, "getDrawings" | "putDrawings">;

export type DrawingStoreEvent =
  | { type: "saved"; symbol: string }
  /** 儲存前才讀到伺服器內容，與本地改動合併後的結果。 */
  | { type: "merged"; drawings: DrawingSet }
  | { type: "error"; op: "load" | "save"; symbol: string; error: unknown };

export interface DrawingStore {
  /** 有未存的改動時回傳本地版本；讀取失敗時發事件並拋出。 */
  load(symbol: string): Promise<DrawingSet>;
  save(drawings: DrawingSet): void;
  /** 立即送出全部未存的改動；失敗不拋出（發事件並保留）。 */
  flush(): Promise<void>;
  /** 還有改動沒存成功的代碼。 */
  pending(): string[];
  subscribe(listener: (event: DrawingStoreEvent) => void): Unsubscribe;
  dispose(): void;
}

interface Entry {
  /** 伺服器內容已讀到。 */
  loaded: boolean;
  drawings: DrawingSet | null;
  version: number;
  savedVersion: number;
  running: Promise<void> | null;
  timer: ReturnType<typeof setTimeout> | undefined;
}

/** 依 id 合併；同 id 以本地版本為準。 */
function merge(server: DrawingSet, local: DrawingSet): DrawingSet {
  const mine = new Map(local.items.map((item) => [item.id, item]));
  const items = server.items.map((item) => mine.get(item.id) ?? item);
  const known = new Set(server.items.map((item) => item.id));
  return { ...local, items: [...items, ...local.items.filter((item) => !known.has(item.id))] };
}

export function createDrawingStore({ api, debounceMs = 800 }: { api: DrawingApi; debounceMs?: number }): DrawingStore {
  const entries = new Map<string, Entry>();
  const listeners = new Set<(event: DrawingStoreEvent) => void>();
  const emit = (event: DrawingStoreEvent) => listeners.forEach((listener) => listener(event));

  const entryOf = (symbol: string): Entry => {
    let entry = entries.get(symbol);
    if (!entry) {
      entry = { loaded: false, drawings: null, version: 0, savedVersion: 0, running: null, timer: undefined };
      entries.set(symbol, entry);
    }
    return entry;
  };
  const dirty = (entry: Entry) => entry.version > entry.savedVersion;

  /** 讀伺服器並併入本地改動；回傳是否真的合併了。 */
  const absorb = async (symbol: string, entry: Entry): Promise<boolean> => {
    const server = await api.getDrawings(symbol);
    const wasLoaded = entry.loaded;
    entry.loaded = true;
    if (!dirty(entry) || !entry.drawings) {
      entry.drawings = server;
      return false;
    }
    if (wasLoaded) return false;
    entry.drawings = merge(server, entry.drawings);
    entry.version++;
    return true;
  };

  const drain = async (symbol: string, entry: Entry): Promise<void> => {
    try {
      while (dirty(entry)) {
        if (!entry.loaded && (await absorb(symbol, entry))) {
          emit({ type: "merged", drawings: entry.drawings as DrawingSet });
        }
        const version = entry.version;
        await api.putDrawings(entry.drawings as DrawingSet);
        entry.savedVersion = version;
        emit({ type: "saved", symbol });
      }
    } catch (error) {
      emit({ type: "error", op: "save", symbol, error });
    }
  };

  /** 同一標的同時只有一條送出流程。 */
  const persist = (symbol: string): Promise<void> => {
    const entry = entryOf(symbol);
    clearTimeout(entry.timer);
    entry.running ??= drain(symbol, entry).finally(() => {
      entry.running = null;
    });
    return entry.running;
  };

  return {
    async load(symbol) {
      const entry = entryOf(symbol);
      if (entry.loaded && dirty(entry)) return entry.drawings as DrawingSet;
      try {
        if (await absorb(symbol, entry)) void persist(symbol);
      } catch (error) {
        emit({ type: "error", op: "load", symbol, error });
        throw error;
      }
      return entry.drawings as DrawingSet;
    },
    save(drawings) {
      const entry = entryOf(drawings.symbol);
      entry.drawings = drawings;
      entry.version++;
      clearTimeout(entry.timer);
      entry.timer = setTimeout(() => void persist(drawings.symbol), debounceMs);
    },
    async flush() {
      await Promise.all([...entries].filter(([, entry]) => dirty(entry)).map(([symbol]) => persist(symbol)));
    },
    pending: () => [...entries].filter(([, entry]) => dirty(entry)).map(([symbol]) => symbol),
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    dispose() {
      entries.forEach((entry) => clearTimeout(entry.timer));
      listeners.clear();
    },
  };
}

/**
 * 接上圖表與存檔。換標的時呼叫 open（在 port.setSeries 之後）；
 * 舊標的未存的改動會先送出。離開頁面前請呼叫 store.flush()。
 */
export function bindDrawingStore(port: ChartPort, store: DrawingStore) {
  let current: string | null = null;
  const unsubscribe = [
    port.onDrawingsChange((drawings) => store.save(drawings)),
    store.subscribe((event) => {
      if (event.type === "merged" && event.drawings.symbol === current) port.setDrawings(event.drawings);
    }),
  ];
  return {
    async open(symbol: string): Promise<void> {
      current = symbol;
      // 不等舊標的存完：伺服器慢時不能卡住新標的的載入
      const flushed = store.flush();
      try {
        const drawings = await store.load(symbol);
        if (current === symbol) port.setDrawings(drawings);
      } catch {
        // store 已發出 error 事件
      }
      await flushed;
    },
    dispose() {
      unsubscribe.forEach((off) => off());
    },
  };
}
