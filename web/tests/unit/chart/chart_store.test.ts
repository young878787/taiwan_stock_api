import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { bindDrawingStore, createDrawingStore, sameItem, type DrawingConflict, type DrawingStoreEvent } from "../../../src/chart/model/drawing/store";
import type { ChartPort } from "../../../src/chart/port";
import type { DrawingSet, QueuedOp } from "../../../src/data";
import { FakeServer, fakeOutbox, gate, ids, item, priceOf, set } from "./chart_support_sync";

const S = "2330";
const settle = () => vi.advanceTimersByTimeAsync(150);

function open(server: FakeServer, leftovers?: Record<string, QueuedOp[]>) {
  const outbox = fakeOutbox(leftovers);
  const store = createDrawingStore({ api: server.api, outbox });
  const events: DrawingStoreEvent[] = [];
  store.subscribe((e) => events.push(e));
  const conflicts = (): DrawingConflict[] => events.flatMap((e) => (e.type === "conflict" ? e.conflict : []));
  return { store, outbox, events, conflicts };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("DrawingStore 送出", () => {
  it("只送有變的線，150 ms 內的改動合併成一筆；先寫佇列再送出", async () => {
    const server = new FakeServer({ [S]: [item("a"), item("b")] });
    const { store, outbox } = open(server);
    await store.load(S);
    store.save(set(S, item("a"), item("b", 101)));
    expect(outbox.saved.get(S)).toMatchObject([{ id: "b", base_rev: 2, sent: false }]);
    await vi.advanceTimersByTimeAsync(100);
    store.save(set(S, item("a"), item("b", 102)));
    expect(server.batches).toHaveLength(0);
    await settle();
    expect(server.batches.map((b) => b.ops.map((op) => op.type))).toEqual([["put"]]);
    expect(server.items(S).map((i) => i.points[0]?.price_raw)).toEqual([100, 102]);
    expect(store.status()).toEqual({ kind: "saved", pending: 0 });
    expect(outbox.saved.get(S)).toEqual([]);
  });

  it("欄位順序不同不算改動", async () => {
    const reordered = Object.fromEntries(Object.entries(item("a")).reverse());
    expect(sameItem(reordered, item("a"))).toBe(true);
    expect(sameItem({ ...reordered, locked: true }, item("a"))).toBe(false);
  });

  it("送出途中又改同一條線：等前一筆有結果，再以新版本為基礎送", async () => {
    const server = new FakeServer();
    const { store, conflicts } = open(server);
    await store.load(S);
    const g = gate();
    server.gate = g.promise;
    store.save(set(S, item("a", 100)));
    await settle();
    store.save(set(S, item("a", 101)));
    await settle();
    expect(server.batches).toHaveLength(1);
    server.gate = null;
    g.open();
    await store.flush();
    expect(server.batches.map((b) => b.ops[0]?.base_rev)).toEqual([0, 1]);
    expect(server.items(S)[0]?.points[0]?.price_raw).toBe(101);
    expect(conflicts()).toEqual([]);
  });

  it("計時到點時佇列剛好已送完：之後的改動照樣送得出去", async () => {
    const server = new FakeServer();
    const { store } = open(server);
    await store.load(S);
    const g = gate();
    server.gate = g.promise;
    store.save(set(S, item("a")));
    await settle(); // a 在途
    store.save(set(S, item("a"), item("b")));
    server.gate = null;
    g.open(); // a 有結果後順便把 b 送完，b 的計時還沒到
    await vi.advanceTimersByTimeAsync(10);
    expect(server.batches).toHaveLength(2);
    await settle();
    store.save(set(S, item("a"), item("b"), item("c")));
    await settle();
    expect(server.items(S).map((i) => i.id)).toEqual(["a", "b", "c"]);
    expect(store.status()).toEqual({ kind: "saved", pending: 0 });
  });

  it("回應遺失：以同一個 op_id 重送，不重複也不誤判衝突", async () => {
    const server = new FakeServer();
    const { store, conflicts } = open(server);
    await store.load(S);
    server.loseResponses = 1;
    store.save(set(S, item("a")));
    await settle();
    expect(store.status()).toEqual({ kind: "offline", pending: 1 });
    store.save(set(S, item("a", 105)));
    await vi.advanceTimersByTimeAsync(5000);
    const [first, second] = server.batches;
    expect(second?.ops[0]?.op_id).toBe(first?.ops[0]?.op_id);
    expect(conflicts()).toEqual([]);
    expect(server.items(S)[0]?.points[0]?.price_raw).toBe(105);
    expect(store.status()).toEqual({ kind: "saved", pending: 0 });
  });

  it("斷線時留在佇列並自動重試；恢復後送完", async () => {
    const server = new FakeServer();
    const { store, outbox } = open(server);
    await store.load(S);
    server.down = true;
    store.save(set(S, item("a"), item("b")));
    await settle();
    expect(store.status()).toEqual({ kind: "offline", pending: 2 });
    expect(outbox.saved.get(S)).toHaveLength(2);
    server.down = false;
    await vi.advanceTimersByTimeAsync(2000);
    expect(server.items(S)).toHaveLength(2);
    expect(store.status().kind).toBe("saved");
  });

  it("伺服器拒收一條：其餘照存，被拒的丟棄並回到伺服器的樣子", async () => {
    const server = new FakeServer({ [S]: [item("a")] });
    const { store, events } = open(server);
    await store.load(S);
    server.rejects.add("bad");
    store.save(set(S, item("a"), item("ok"), item("bad")));
    await store.flush();
    expect(server.items(S).map((i) => i.id)).toEqual(["a", "ok"]);
    expect(ids(store.current(S))).toEqual(["a", "ok"]);
    expect(events).toContainEqual(expect.objectContaining({ type: "error", op: "save" }));
    expect(store.status().pending).toBe(0);
  });

  it("超過一批的量會分批送完", async () => {
    const server = new FakeServer();
    const { store } = open(server);
    await store.load(S);
    store.save(set(S, ...Array.from({ length: 250 }, (_, i) => item(`i${i}`))));
    await store.flush();
    expect(server.batches.map((b) => b.ops.length)).toEqual([100, 100, 50]);
    expect(server.items(S)).toHaveLength(250);
  });
});

describe("DrawingStore 讀取與接手", () => {
  it("讀取完成前的改動不會蓋掉伺服器內容", async () => {
    const server = new FakeServer({ [S]: [item("server")] });
    const { store } = open(server);
    const g = gate();
    server.gate = g.promise;
    const loading = store.load(S);
    store.save(set(S, item("local")));
    server.gate = null;
    g.open();
    expect(ids(await loading)).toEqual(["server", "local"]);
    await store.flush();
    expect(server.items(S).map((i) => i.id)).toEqual(["server", "local"]);
  });

  it("讀取失敗會自動重試，成功後通知畫面", async () => {
    const server = new FakeServer({ [S]: [item("a")] });
    const { store, events } = open(server);
    server.down = true;
    await expect(store.load(S)).rejects.toThrow();
    server.down = false;
    await vi.advanceTimersByTimeAsync(2000);
    const changed = events.filter((e) => e.type === "changed").at(-1);
    expect(changed?.type === "changed" && ids(changed.drawings)).toEqual(["a"]);
  });

  it("接手上一個分頁沒送完的操作：補送，畫面也看得到", async () => {
    const server = new FakeServer({ [S]: [item("a")] });
    const left: QueuedOp = { op_id: crypto.randomUUID(), id: "late", item: item("late"), base_rev: 1, sent: true };
    const { store } = open(server, { [S]: [left] });
    expect(ids(await store.load(S))).toEqual(["a", "late"]);
    await store.flush();
    expect(server.items(S).map((i) => i.id)).toEqual(["a", "late"]);
  });
});

describe("DrawingStore 多裝置", () => {
  it("收到通知只取增量；自己造成的與舊的不取", async () => {
    const server = new FakeServer({ [S]: [item("a"), item("b")] });
    const outbox = fakeOutbox();
    const store = createDrawingStore({ api: server.api, outbox, clientId: "me" });
    await store.load(S);
    const gets = server.gets;
    server.write(S, "a", item("a", 200));
    server.write(S, "b", null);
    store.receive({ symbol: S, rev: 4, client_id: "me" });
    store.receive({ symbol: S, rev: 2, client_id: "other" });
    store.receive({ symbol: "2454", rev: 9, client_id: "other" });
    await settle();
    expect(server.gets).toBe(gets);
    store.receive({ symbol: S, rev: 4, client_id: "other" });
    await settle();
    expect(server.gets).toBe(gets + 1);
    expect(ids(store.current(S))).toEqual(["a"]);
    expect(priceOf(store.current(S), "a")).toBe(200);
  });

  it("兩邊改同一條：採伺服器版本並回報；選擇覆蓋後以我的為準", async () => {
    const server = new FakeServer({ [S]: [item("a")] });
    const { store, conflicts } = open(server);
    await store.load(S);
    server.write(S, "a", item("a", 200));
    store.save(set(S, item("a", 150)));
    await store.flush();
    expect(priceOf(store.current(S), "a")).toBe(200);
    expect(conflicts()).toMatchObject([{ id: "a", mine: { points: [{ price_raw: 150 }] }, theirs: { points: [{ price_raw: 200 }] } }]);
    store.overwrite(conflicts()[0] as DrawingConflict);
    await store.flush();
    expect(server.items(S)[0]?.points[0]?.price_raw).toBe(150);
    expect(conflicts()).toHaveLength(1);
  });

  it("兩邊改不同條：都保留，不算衝突", async () => {
    const server = new FakeServer({ [S]: [item("a"), item("b")] });
    const { store, conflicts } = open(server);
    await store.load(S);
    server.write(S, "a", item("a", 200));
    store.save(set(S, item("a"), item("b", 150)));
    await store.flush();
    expect(store.current(S)?.items.map((i) => i.points[0]?.price_raw)).toEqual([200, 150]);
    expect(conflicts()).toEqual([]);
  });

  it("我改的線已在別處刪除：回報衝突，覆蓋＝重新建立；兩邊都刪則不打擾", async () => {
    const server = new FakeServer({ [S]: [item("a"), item("b")] });
    const { store, conflicts } = open(server);
    await store.load(S);
    server.write(S, "a", null);
    server.write(S, "b", null);
    store.save(set(S, item("a", 150)));
    await store.flush();
    expect(ids(store.current(S))).toEqual([]);
    expect(conflicts()).toMatchObject([{ id: "a", theirs: null }]);
    store.overwrite(conflicts()[0] as DrawingConflict);
    await store.flush();
    expect(server.items(S).map((i) => i.id)).toEqual(["a"]);
  });

  it("送出途中到達的通知不會讓本地未送的改動消失", async () => {
    const server = new FakeServer({ [S]: [item("a"), item("b")] });
    const { store, conflicts } = open(server);
    await store.load(S);
    server.write(S, "b", item("b", 300));
    store.save(set(S, item("a", 111), item("b")));
    store.receive({ symbol: S, rev: 3, client_id: "other" });
    await store.flush();
    expect(store.current(S)?.items.map((i) => i.points[0]?.price_raw)).toEqual([111, 300]);
    expect(conflicts()).toEqual([]);
  });
});

describe("復原／重做", () => {
  it("新增、修改、刪除都能復原與重做，並寫回伺服器", async () => {
    const server = new FakeServer({ [S]: [item("a")] });
    const { store } = open(server);
    await store.load(S);
    store.save(set(S, item("a"), item("b")));
    store.save(set(S, item("a"), item("b", 120)));
    store.save(set(S, item("b", 120)));
    expect(store.history(S)).toEqual({ undo: 3, redo: 0 });
    store.undo(S);
    expect(ids(store.current(S))?.sort()).toEqual(["a", "b"]);
    store.undo(S);
    expect(priceOf(store.current(S), "b")).toBe(100);
    store.undo(S);
    expect(ids(store.current(S))).toEqual(["a"]);
    expect(store.undo(S)).toBe(false);
    store.redo(S);
    store.redo(S);
    expect(priceOf(store.current(S), "b")).toBe(120);
    await store.flush();
    expect(server.items(S).map((i) => [i.id, i.points[0]?.price_raw])).toEqual([["a", 100], ["b", 120]]);
    store.save(set(S, item("a", 90), item("b", 120)));
    expect(store.history(S).redo).toBe(0);
  });

  it("那條線已在別處改過：不復原，免得蓋掉別人的改動", async () => {
    const server = new FakeServer({ [S]: [item("a")] });
    const { store, events } = open(server);
    await store.load(S);
    store.save(set(S, item("a", 110)));
    await store.flush();
    server.write(S, "a", item("a", 300));
    store.receive({ symbol: S, rev: 3, client_id: "other" });
    await store.flush();
    expect(store.undo(S)).toBe(false);
    expect(priceOf(store.current(S), "a")).toBe(300);
    expect(events).toContainEqual(expect.objectContaining({ type: "error", op: "undo" }));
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
  it("切換標的前先把舊標的送出；切回來立刻看到手上的內容", async () => {
    const server = new FakeServer({ "2454": [item("x")] });
    const { store } = open(server);
    const { port, shown, draw } = fakePort();
    const binding = bindDrawingStore(port, store);
    await binding.open(S);
    draw(set(S, item("a")));
    await binding.open("2454");
    expect(server.items(S).map((i) => i.id)).toEqual(["a"]);
    expect(ids(shown.at(-1))).toEqual(["x"]);
    const g = gate();
    server.gate = g.promise;
    const back = binding.open(S);
    expect(shown.at(-1)).toMatchObject({ symbol: S, items: [{ id: "a" }] });
    server.gate = null;
    g.open();
    await back;
    binding.dispose();
    draw(set("2454", item("y")));
    expect(store.status().pending).toBe(0);
  });

  it("載入回來時已換到別檔：不把舊標的的線條塞給圖表", async () => {
    const server = new FakeServer();
    const { store } = open(server);
    const { port, shown } = fakePort();
    const binding = bindDrawingStore(port, store);
    const g = gate();
    server.gate = g.promise;
    const first = binding.open(S);
    const second = binding.open("2454");
    server.gate = null;
    g.open();
    await Promise.all([first, second]);
    expect(new Set(shown.map((d) => d.symbol))).toEqual(new Set(["2454"]));
  });

  it("載入失敗只發事件，不讓呼叫端拋例外", async () => {
    const server = new FakeServer();
    server.down = true;
    const { store, events } = open(server);
    const { port, shown } = fakePort();
    await bindDrawingStore(port, store).open(S);
    expect(shown).toHaveLength(0);
    expect(events).toContainEqual(expect.objectContaining({ type: "error", op: "load" }));
  });
});
