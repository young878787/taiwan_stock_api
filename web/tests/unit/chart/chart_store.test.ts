import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { bindDrawingStore, createDrawingStore, type DrawingApi, type DrawingStoreEvent } from "../../../src/chart/model/store";
import type { ChartPort } from "../../../src/chart/port";
import type { DrawingItem, DrawingSet } from "../../../src/data";

const item = (id: string, price = 100): DrawingItem => ({
  id,
  tool: "horizontal_line",
  points: [{ time: "2026-12-18", price_raw: price }],
  created_mode: "raw",
  created_at: "2026-12-22T00:00:00Z",
});
const set = (symbol: string, ...items: DrawingItem[]): DrawingSet => ({ schema_version: 1, symbol, interval: "1d", items });

/** 記錄請求、可手動讓下一次失敗或卡住的假伺服器。 */
function fakeApi(initial: Record<string, DrawingSet> = {}) {
  const server = new Map(Object.entries(initial));
  const puts: DrawingSet[] = [];
  const state = { failGet: 0, failPut: 0, gate: null as Promise<void> | null };
  const api: DrawingApi = {
    async getDrawings(symbol) {
      await state.gate;
      if (state.failGet > 0) {
        state.failGet--;
        throw new Error("GET 失敗");
      }
      return structuredClone(server.get(symbol) ?? set(symbol));
    },
    async putDrawings(drawings) {
      await state.gate;
      if (state.failPut > 0) {
        state.failPut--;
        throw new Error("PUT 失敗");
      }
      puts.push(structuredClone(drawings));
      server.set(drawings.symbol, structuredClone(drawings));
    },
  };
  return { api, server, puts, state };
}

const gate = () => {
  let open = () => {};
  const promise = new Promise<void>((resolve) => (open = resolve));
  return { promise, open };
};

const ids = (drawings: DrawingSet | undefined) => drawings?.items.map((i) => i.id);

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("DrawingStore", () => {
  it("變更後 debounce 合併成一次 PUT", async () => {
    const { api, puts } = fakeApi();
    const store = createDrawingStore({ api, debounceMs: 500 });
    await store.load("2330");
    store.save(set("2330", item("a")));
    await vi.advanceTimersByTimeAsync(499);
    store.save(set("2330", item("a"), item("b")));
    expect(puts).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(500);
    expect(puts.map(ids)).toEqual([["a", "b"]]);
    expect(store.pending()).toEqual([]);
  });

  it("flush 立即送出（切換標的前）", async () => {
    const { api, puts } = fakeApi();
    const store = createDrawingStore({ api, debounceMs: 60_000 });
    await store.load("2330");
    store.save(set("2330", item("a")));
    await store.flush();
    expect(puts).toHaveLength(1);
  });

  it("儲存失敗保留在記憶體、回報事件，下次再送；重新載入拿到本地版本", async () => {
    const { api, puts, state } = fakeApi({ "2330": set("2330", item("old")) });
    const store = createDrawingStore({ api });
    const events: DrawingStoreEvent[] = [];
    store.subscribe((e) => events.push(e));
    await store.load("2330");
    state.failPut = 1;
    store.save(set("2330", item("new")));
    await store.flush();
    expect(events.at(-1)).toMatchObject({ type: "error", op: "save", symbol: "2330" });
    expect(store.pending()).toEqual(["2330"]);
    expect(ids(await store.load("2330"))).toEqual(["new"]);
    await store.flush();
    expect(puts.map(ids)).toEqual([["new"]]);
    expect(events.at(-1)).toEqual({ type: "saved", symbol: "2330" });
  });

  it("送出途中又有改動：送完再送最新版", async () => {
    const { api, puts, state } = fakeApi();
    const store = createDrawingStore({ api, debounceMs: 10 });
    await store.load("2330");
    const g = gate();
    state.gate = g.promise;
    store.save(set("2330", item("a")));
    await vi.advanceTimersByTimeAsync(10);
    store.save(set("2330", item("a"), item("b")));
    await vi.advanceTimersByTimeAsync(10);
    state.gate = null;
    g.open();
    await store.flush();
    expect(puts.map(ids)).toEqual([["a"], ["a", "b"]]);
  });

  it("載入完成前的改動不得蓋掉伺服器內容：合併後才存", async () => {
    const { api, puts, state } = fakeApi({ "2330": set("2330", item("server")) });
    const store = createDrawingStore({ api, debounceMs: 10 });
    const g = gate();
    state.gate = g.promise;
    const loading = store.load("2330");
    store.save(set("2330", item("local")));
    state.gate = null;
    g.open();
    expect(ids(await loading)).toEqual(["server", "local"]);
    await store.flush();
    expect(puts.map(ids)).toEqual([["server", "local"]]);
  });

  it("載入失敗時不 PUT；之後讀得到了才合併送出", async () => {
    const { api, puts, state } = fakeApi({ "2330": set("2330", item("server")) });
    const store = createDrawingStore({ api });
    const events: DrawingStoreEvent[] = [];
    store.subscribe((e) => events.push(e));
    state.failGet = 2;
    await expect(store.load("2330")).rejects.toThrow("GET 失敗");
    store.save(set("2330", item("local")));
    await store.flush();
    expect(puts).toHaveLength(0);
    expect(store.pending()).toEqual(["2330"]);
    await store.flush();
    expect(puts.map(ids)).toEqual([["server", "local"]]);
    const merged = events.find((e) => e.type === "merged");
    expect(merged && ids(merged.drawings)).toEqual(["server", "local"]);
  });
});

/** 只含 binder 用到的部分。 */
function fakePort() {
  let change: (d: DrawingSet) => void = () => {};
  const shown: DrawingSet[] = [];
  const port = {
    setDrawings: (d: DrawingSet) => shown.push(d),
    onDrawingsChange: (listener: (d: DrawingSet) => void) => {
      change = listener;
      return () => {
        change = () => {};
      };
    },
  } as unknown as ChartPort;
  return { port, shown, draw: (d: DrawingSet) => change(d) };
}

describe("bindDrawingStore", () => {
  it("切換標的前先把舊標的送出；載入結果交給圖表", async () => {
    const { api, puts } = fakeApi({ "2454": set("2454", item("x")) });
    const store = createDrawingStore({ api, debounceMs: 60_000 });
    const { port, shown, draw } = fakePort();
    const binding = bindDrawingStore(port, store);
    await binding.open("2330");
    draw(set("2330", item("a")));
    expect(puts).toHaveLength(0);
    await binding.open("2454");
    expect(puts.map((p) => p.symbol)).toEqual(["2330"]);
    expect(shown.map((d) => d.symbol)).toEqual(["2330", "2454"]);
    expect(ids(shown.at(-1))).toEqual(["x"]);
    binding.dispose();
    draw(set("2454", item("y")));
    expect(store.pending()).toEqual([]);
  });

  it("載入回來時已換到別檔：不把舊標的的線條塞給圖表", async () => {
    const { api, state } = fakeApi();
    const store = createDrawingStore({ api });
    const { port, shown } = fakePort();
    const binding = bindDrawingStore(port, store);
    const g = gate();
    state.gate = g.promise;
    const first = binding.open("2330");
    const second = binding.open("2454");
    state.gate = null;
    g.open();
    await Promise.all([first, second]);
    expect(shown.map((d) => d.symbol)).toEqual(["2454"]);
  });

  it("載入失敗只發事件，不讓呼叫端拋例外", async () => {
    const { api, state } = fakeApi();
    const store = createDrawingStore({ api });
    const events: DrawingStoreEvent[] = [];
    store.subscribe((e) => events.push(e));
    state.failGet = 1;
    const { port, shown } = fakePort();
    await bindDrawingStore(port, store).open("2330");
    expect(shown).toHaveLength(0);
    expect(events).toMatchObject([{ type: "error", op: "load" }]);
  });
});
