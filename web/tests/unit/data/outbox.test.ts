import { describe, expect, it, vi } from "vitest";

import { createOutbox, type KeyValue, type QueuedOp } from "../../../src/data";

const op = (id: string): QueuedOp => ({ op_id: `op-${id}`, id, item: null, base_rev: 1, sent: false });
const fail = (error: unknown) => {
  throw error;
};

function memory(): KeyValue & { map: Map<string, unknown> } {
  const map = new Map<string, unknown>();
  return {
    map,
    get: async (key) => structuredClone(map.get(key)),
    set: async (key, value) => void map.set(key, structuredClone(value)),
    delete: async (key) => void map.delete(key),
    keys: async () => [...map.keys()],
  };
}

/** 依名稱排隊的互斥鎖；release 模擬分頁關閉。 */
function fakeLocks() {
  const tails = new Map<string, Promise<unknown>>();
  const closers = new Map<string, () => void>();
  const locks = {
    request(name: string, run: () => Promise<unknown>) {
      const closed = new Promise<void>((resolve) => closers.set(name, closers.get(name) ?? resolve));
      const result = (tails.get(name) ?? Promise.resolve()).then(() => Promise.race([run(), closed]));
      tails.set(name, result);
      return result;
    },
  } as unknown as LockManager;
  return { locks, close: (clientId: string) => closers.get(`kstock-tab-${clientId}`)?.() };
}

describe("線條待送佇列", () => {
  it("各分頁各自一份，清空後不留鍵", async () => {
    const storage = memory();
    const { locks } = fakeLocks();
    const a = createOutbox({ clientId: "a", userId: "u", open: () => storage, locks, onError: fail });
    const b = createOutbox({ clientId: "b", userId: "u", open: () => storage, locks, onError: fail });
    await a.put("2330", [op("1")]);
    await b.put("2330", [op("2")]);
    expect([...storage.map.keys()]).toEqual(["a/2330", "b/2330"]);
    await a.put("2330", []);
    expect([...storage.map.keys()]).toEqual(["b/2330"]);
  });

  it("別的分頁還開著時不動它的佇列；關閉後才接手，接手完成才刪除", async () => {
    const storage = memory();
    const { locks, close } = fakeLocks();
    const a = createOutbox({ clientId: "a", userId: "u", open: () => storage, locks, onError: fail });
    await a.put("2330", [op("1")]);
    await a.put("2454", [op("2")]);
    const received: string[] = [];
    const b = createOutbox({ clientId: "b", userId: "u", open: () => storage, locks, onError: fail });
    b.adopt(async (symbol, ops) => {
      expect(storage.map.has(`a/${symbol}`)).toBe(true);
      received.push(`${symbol}:${ops.map((o) => o.id)}`);
    });
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(received).toEqual([]);
    close("a");
    await vi.waitFor(() => expect(received).toEqual(["2330:1", "2454:2"]));
    await vi.waitFor(() => expect(storage.map.size).toBe(0));
  });

  it("沒有 Web Locks（非安全內容）：直接接手", async () => {
    const storage = memory();
    storage.map.set("old/2330", [op("1")]);
    const received: string[] = [];
    createOutbox({ clientId: "b", userId: "u", open: () => storage, locks: undefined, onError: fail }).adopt(async (symbol) => void received.push(symbol));
    await vi.waitFor(() => expect(storage.map.size).toBe(0));
    expect(received).toEqual(["2330"]);
  });

  it("每人一個資料庫：乙登入後拿不到甲沒送完的線條", async () => {
    const databases = new Map<string, ReturnType<typeof memory>>();
    const open = (name: string) => {
      const database = databases.get(name) ?? memory();
      databases.set(name, database);
      return database;
    };
    const { locks, close } = fakeLocks();
    const shared = { open, locks, onError: fail };
    await createOutbox({ ...shared, clientId: "a", userId: "甲" }).put("2330", [op("1")]);
    close("a");
    const received: string[] = [];
    const take = async (symbol: string) => void received.push(symbol);
    createOutbox({ ...shared, clientId: "b", userId: "乙" }).adopt(take);
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(received).toEqual([]);
    createOutbox({ ...shared, clientId: "c", userId: "甲" }).adopt(take);
    await vi.waitFor(() => expect(received).toEqual(["2330"]));
    expect([...databases.keys()]).toEqual(["kstock-outbox-甲", "kstock-outbox-乙"]);
  });

  it("加入帳號之前留下的佇列只給管理者，接手後就清空", async () => {
    const legacy = memory();
    legacy.map.set("old/2330", [op("1")]);
    const own = memory();
    const open = (name: string) => (name === "kstock-outbox" ? legacy : own);
    const received: string[] = [];
    const take = async (symbol: string) => void received.push(symbol);
    createOutbox({ clientId: "a", userId: "u", open, locks: undefined, onError: fail }).adopt(take);
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(received).toEqual([]);
    createOutbox({ clientId: "b", userId: "u", adoptLegacy: true, open, locks: undefined, onError: fail }).adopt(take);
    await vi.waitFor(() => expect(legacy.map.size).toBe(0));
    expect(received).toEqual(["2330"]);
  });

  it("儲存失敗只回報，不影響操作", async () => {
    const onError = vi.fn();
    const storage = { ...memory(), set: async () => Promise.reject(new Error("quota")) };
    await createOutbox({ clientId: "a", userId: "u", open: () => storage, locks: undefined, onError }).put("2330", [op("1")]);
    expect(onError).toHaveBeenCalledOnce();
  });
});
