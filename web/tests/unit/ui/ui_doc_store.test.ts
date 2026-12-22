import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../../src/data/http";
import { createDocStore, type DocEvent } from "../../../src/ui/state/doc_store";

interface Doc {
  id: string;
  name: string;
  interval: string;
  items: string[];
  updated_at: string;
}

const doc = (patch: Partial<Doc> = {}): Doc => ({ id: "a", name: "預設", interval: "1d", items: [], updated_at: "2026-12-20T00:00:00Z", ...patch });

function server(initial: Doc[] = [doc()]) {
  const docs = new Map(initial.map((d) => [d.id, d]));
  const puts: Doc[] = [];
  let failing = false;
  return {
    docs,
    puts,
    fail(on: boolean) {
      failing = on;
    },
    api: {
      async get(id: string): Promise<Doc> {
        if (failing) throw new ApiError(0, "連不上", null);
        const found = docs.get(id);
        if (!found) throw new ApiError(404, "not found", null);
        return structuredClone(found);
      },
      async put(value: Doc): Promise<void> {
        if (failing) throw new ApiError(0, "連不上", null);
        docs.set(value.id, structuredClone(value));
        puts.push(structuredClone(value));
      },
    },
  };
}

function setup(initial?: Doc[]) {
  const remote = server(initial);
  const store = createDocStore<Doc>({ api: remote.api, debounceMs: 100 });
  const events: DocEvent<Doc>[] = [];
  store.subscribe((event) => events.push(event));
  return { remote, store, events };
}

const rename = (name: string) => (d: Doc) => ({ ...d, name });
const append = (item: string) => (d: Doc) => ({ ...d, items: [...d.items, item] });

describe("遠端文件儲存（版面、自選）", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("去抖：連續修改只送一次，本地視圖立即更新", async () => {
    const { remote, store } = setup();
    store.adopt(doc());
    expect(store.update("a", rename("甲")).name).toBe("甲");
    store.update("a", rename("乙"));
    expect(remote.puts).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(100);
    expect(remote.puts.map((d) => d.name)).toEqual(["乙"]);
    expect(remote.puts[0]?.updated_at).not.toBe("2026-12-20T00:00:00Z");
    expect(store.dirty("a")).toBe(false);
  });

  it("別的分頁改過：把本頁的操作套到伺服器版本上，不整份覆蓋，並通知", async () => {
    const { remote, store, events } = setup();
    store.adopt(doc());
    remote.docs.set("a", doc({ interval: "1w", items: ["他頁"], updated_at: "2026-12-21T00:00:00Z" }));
    store.update("a", append("本頁"));
    await store.flush();
    expect(remote.docs.get("a")).toMatchObject({ interval: "1w", items: ["他頁", "本頁"] });
    expect(store.view("a")).toMatchObject({ interval: "1w", items: ["他頁", "本頁"] });
    expect(events.some((e) => e.type === "merged")).toBe(true);
  });

  it("伺服器只改了 updated_at（內容相同）不算衝突", async () => {
    const { remote, store, events } = setup();
    store.adopt(doc());
    remote.docs.set("a", doc({ updated_at: "2026-12-22T00:00:00Z" }));
    store.update("a", rename("甲"));
    await store.flush();
    expect(events.some((e) => e.type === "merged")).toBe(false);
  });

  it("別的分頁刪掉了：不復活，回報 deleted", async () => {
    const { remote, store, events } = setup();
    store.adopt(doc());
    remote.docs.delete("a");
    store.update("a", rename("甲"));
    await store.flush();
    expect(remote.puts).toHaveLength(0);
    expect(events.at(-1)).toMatchObject({ type: "deleted", id: "a" });
    expect(store.view("a")).toBeUndefined();
  });

  it("失敗保留改動並回報；恢復後 flush 補送", async () => {
    const { remote, store, events } = setup();
    store.adopt(doc());
    remote.fail(true);
    store.update("a", rename("甲"));
    await store.flush();
    expect(events.at(-1)).toMatchObject({ type: "error", id: "a" });
    expect(store.dirty("a")).toBe(true);
    remote.fail(false);
    await store.flush();
    expect(remote.docs.get("a")?.name).toBe("甲");
    expect(store.dirty("a")).toBe(false);
  });

  it("新文件直接 PUT（不先讀，伺服器還沒有）", async () => {
    const { remote, store } = setup([]);
    await store.create(doc({ id: "b" }));
    expect(remote.docs.has("b")).toBe(true);
  });

  it("送出中又改動：第二次修改不遺失", async () => {
    const { remote, store } = setup();
    store.adopt(doc());
    store.update("a", append("一"));
    const first = store.flush();
    store.update("a", append("二"));
    await first;
    await store.flush();
    expect(remote.docs.get("a")?.items).toEqual(["一", "二"]);
  });

  it("重新讀到清單時（adopt），未送出的改動仍套在新版本上", () => {
    const { store } = setup();
    store.adopt(doc());
    store.update("a", append("本頁"));
    store.adopt(doc({ items: ["他頁"] }));
    expect(store.view("a")?.items).toEqual(["他頁", "本頁"]);
  });

  it("forget 後不再送出", async () => {
    const { remote, store } = setup();
    store.adopt(doc());
    store.update("a", rename("甲"));
    store.forget("a");
    await vi.advanceTimersByTimeAsync(500);
    expect(remote.puts).toHaveLength(0);
  });

  it("changes() 給出尚未送出的欄位（離開頁面時暫存用）", () => {
    const { store } = setup();
    store.adopt(doc());
    expect(store.changes("a")).toBeNull();
    store.update("a", rename("甲"));
    expect(store.changes("a")).toEqual({ name: "甲" });
  });
});
