import "fake-indexeddb/auto";
import { describe, expect, it } from "vitest";
import { createApiClient } from "../../../src/data/api";
import { createIdbCache, type DataCache } from "../../../src/data/cache";
import { columnsToRows } from "../../../src/data/columns";
import { createBarsLoader, loadSymbolList, type BarsLoader, type LoadEvent } from "../../../src/data/loader";
import { createShare } from "../../../src/data/reading/share";
import type { SymbolMeta } from "../../../src/data/types/market";
import { contractBytes, contractJson } from "./fixtures";

const HIST = "fixtures/kbr/nulls_3.kbr"; // 2008～2016，3 根
const TAIL = "fixtures/kbr/basic_4.kbr"; // 2026-12，4 根
const baseMeta = contractJson<SymbolMeta>("examples/api/symbol_meta/valid_2330.json");

type Part = "tail" | "hist";
const chunkUrl = (symbol: string, part: Part, hash: string) => `/serve/bars/daily/${symbol}.${part}.${hash}.kbr`;

function metaFor(symbol: string, hashes: Partial<Record<Part, string>> = { tail: "aaaaaaaa", hist: "bbbbbbbb" }): SymbolMeta {
  const files: Record<Part, string> = { tail: TAIL, hist: HIST };
  return {
    ...baseMeta,
    symbol,
    chunks: (Object.entries(hashes) as [Part, string][]).map(([part, hash]) => {
      const bytes = contractBytes(files[part]).byteLength;
      return {
        part,
        url: chunkUrl(symbol, part, hash),
        rows: part === "tail" ? 4 : 3,
        first_date: null,
        last_date: null,
        sha256: hash.padEnd(64, "0"),
        bytes,
      };
    }),
  };
}

/** 假伺服器：依 metas 回應 meta（含 ETag／304）與分塊；可設離線、可攔住某個路徑。 */
function server(metas: Record<string, SymbolMeta>) {
  const requests: string[] = [];
  const holds = new Map<string, Promise<void>>();
  const state = { offline: false, ignoreAbort: false };
  const fetchStub = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    requests.push(url);
    if (state.offline) throw new TypeError("offline");
    await holds.get(url);
    if (!state.ignoreAbort) init?.signal?.throwIfAborted();
    const symbol = url.match(/symbols\/(\w+)\/meta/)?.[1];
    if (symbol) {
      const meta = metas[symbol];
      if (!meta) return Response.json({ detail: "查無標的" }, { status: 404 });
      const etag = `"${JSON.stringify(meta.chunks.map((c) => c.url))}"`;
      if (new Headers(init?.headers).get("if-none-match") === etag) return new Response(null, { status: 304 });
      return Response.json(meta, { headers: { ETag: etag } });
    }
    if (url === "/api/v2/symbols") {
      return Response.json({ schema_version: 1, data_version: "2026-12-18+3f2a9c1d", symbols: [] }, { headers: { ETag: '"s"' } });
    }
    return new Response(contractBytes(url.includes(".tail.") ? TAIL : HIST));
  };
  const hold = (url: string) => {
    let release = () => {};
    holds.set(url, new Promise<void>((resolve) => (release = resolve)));
    return () => {
      holds.delete(url);
      release();
    };
  };
  return { requests, state, hold, api: createApiClient({ fetch: fetchStub as typeof fetch }) };
}

let sequence = 0;
const freshCache = (): DataCache => createIdbCache(`test-${sequence++}`);

function recorder() {
  const events: LoadEvent[] = [];
  const summary = () => events.map((e) => (e.type === "meta" ? `meta:${e.symbol}` : `${e.type}:${e.symbol}:${e.bars.n}`));
  return { events, summary, push: (e: LoadEvent) => void events.push(e) };
}

const chunkKeys = async (cache: DataCache) => (await cache.keys()).filter((k) => k.startsWith("chunk:")).sort();
const until = async (condition: () => boolean) => {
  for (let i = 0; i < 200 && !condition(); i++) await new Promise((resolve) => setTimeout(resolve, 1));
  expect(condition()).toBe(true);
};

describe("meta → tail → hist", () => {
  it("分段回報；tail 在 hist 抓回來之前就送出", async () => {
    const s = server({ "2330": metaFor("2330") });
    const release = s.hold(chunkUrl("2330", "hist", "bbbbbbbb"));
    const loader = createBarsLoader({ api: s.api, cache: freshCache() });
    const r = recorder();
    const done = loader.load("2330", r.push);
    await until(() => r.events.length === 2);
    expect(r.summary()).toEqual(["meta:2330", "tail:2330:4"]);
    release();
    expect(await done).toBe("complete");
    expect(r.summary()).toEqual(["meta:2330", "tail:2330:4", "complete:2330:7"]);
    const last = r.events[2];
    expect(last?.type === "complete" && columnsToRows(last.bars).map((row) => row.date)).toEqual([
      "2008-01-02",
      "2008-01-03",
      "2016-02-29",
      "2026-12-15",
      "2026-12-16",
      "2026-12-17",
      "2026-12-18",
    ]);
  });

  it("只有 tail（新上市）與沒有分塊", async () => {
    const s = server({ "7000": metaFor("7000", { tail: "aaaaaaaa" }), "7001": metaFor("7001", {}) });
    const loader = createBarsLoader({ api: s.api, cache: freshCache() });
    const r = recorder();
    await loader.load("7000", r.push);
    await loader.load("7001", r.push);
    expect(r.summary()).toEqual(["meta:7000", "tail:7000:4", "complete:7000:4", "meta:7001", "tail:7001:0", "complete:7001:0"]);
  });

  it("查無標的拋 ApiError", async () => {
    const loader = createBarsLoader({ api: server({}).api, cache: freshCache() });
    await expect(loader.load("9999", () => {})).rejects.toHaveProperty("status", 404);
  });

  it("分塊列數與 meta 不符時拋錯且不快取", async () => {
    const meta = metaFor("2330", { tail: "aaaaaaaa" });
    meta.chunks = meta.chunks.map((chunk) => ({ ...chunk, rows: 5 }));
    const cache = freshCache();
    const loader = createBarsLoader({ api: server({ "2330": meta }).api, cache });
    await expect(loader.load("2330", () => {})).rejects.toThrow(/不符/);
    expect(await cache.keys()).toEqual([]);
  });
});

describe("IndexedDB 快取與 ETag", () => {
  it("第二次只重驗證 meta（304），分塊不再下載", async () => {
    const s = server({ "2330": metaFor("2330") });
    const cache = freshCache();
    await createBarsLoader({ api: s.api, cache }).load("2330", () => {});
    s.requests.length = 0;
    const r = recorder();
    await createBarsLoader({ api: s.api, cache }).load("2330", r.push);
    expect(s.requests).toEqual(["/api/v2/symbols/2330/meta"]);
    expect(r.summary()).toEqual(["meta:2330", "tail:2330:4", "complete:2330:7"]);
  });

  it("離線用快取的 meta 與分塊，並標示 offline", async () => {
    const s = server({ "2330": metaFor("2330") });
    const loader = createBarsLoader({ api: s.api, cache: freshCache() });
    await loader.load("2330", () => {});
    s.state.offline = true;
    const r = recorder();
    expect(await loader.load("2330", r.push)).toBe("complete");
    expect(r.events[0]).toMatchObject({ type: "meta", offline: true });
    expect(r.summary()[2]).toBe("complete:2330:7");
  });

  it("離線且沒有快取就拋錯", async () => {
    const s = server({});
    s.state.offline = true;
    const loader = createBarsLoader({ api: s.api, cache: freshCache() });
    await expect(loader.load("2330", () => {})).rejects.toHaveProperty("status", 0);
  });

  it("雜湊更新後，同一標的只留最新分塊，別的標的不受影響", async () => {
    const metas = { "2330": metaFor("2330"), "2317": metaFor("2317") };
    const s = server(metas);
    const cache = freshCache();
    const loader = createBarsLoader({ api: s.api, cache });
    await loader.load("2317", () => {});
    await loader.load("2330", () => {});
    metas["2330"] = metaFor("2330", { tail: "cccccccc", hist: "bbbbbbbb" });
    await loader.load("2330", () => {});
    expect(await chunkKeys(cache)).toEqual(
      [
        chunkUrl("2317", "hist", "bbbbbbbb"),
        chunkUrl("2317", "tail", "aaaaaaaa"),
        chunkUrl("2330", "hist", "bbbbbbbb"),
        chunkUrl("2330", "tail", "cccccccc"),
      ].map((url) => `chunk:${url}`),
    );
  });

  it("新版分塊沒抓齊前不覆蓋舊快照（之後離線仍可用舊資料）", async () => {
    const metas = { "2330": metaFor("2330") };
    const s = server(metas);
    const cache = freshCache();
    const loader = createBarsLoader({ api: s.api, cache });
    await loader.load("2330", () => {});
    metas["2330"] = metaFor("2330", { tail: "cccccccc", hist: "dddddddd" });
    const release = s.hold(chunkUrl("2330", "hist", "dddddddd"));
    const pending = loader.load("2330", () => {});
    await until(() => s.requests.includes(chunkUrl("2330", "hist", "dddddddd")));
    loader.cancel();
    release();
    expect(await pending).toBe("aborted");
    s.state.offline = true;
    const r = recorder();
    await loader.load("2330", r.push);
    expect(r.summary()[2]).toBe("complete:2330:7");
  });

  it("快取內容損毀時丟棄並重新下載", async () => {
    const s = server({ "2330": metaFor("2330") });
    const cache = freshCache();
    const loader = createBarsLoader({ api: s.api, cache });
    await loader.load("2330", () => {});
    await cache.set(`chunk:${chunkUrl("2330", "tail", "aaaaaaaa")}`, new ArrayBuffer(3));
    s.requests.length = 0;
    expect(await loader.load("2330", () => {})).toBe("complete");
    expect(s.requests).toContain(chunkUrl("2330", "tail", "aaaaaaaa"));
  });

  it("IndexedDB 壞掉不影響載入，錯誤交給 onCacheError", async () => {
    const boom = () => Promise.reject(new Error("quota"));
    const errors: unknown[] = [];
    const loader = createBarsLoader({
      api: server({ "2330": metaFor("2330") }).api,
      cache: { get: boom, set: boom, delete: boom, keys: boom },
      onCacheError: (error) => errors.push(error),
    });
    const r = recorder();
    expect(await loader.load("2330", r.push)).toBe("complete");
    expect(r.summary()[2]).toBe("complete:2330:7");
    expect(errors.length).toBeGreaterThan(0);
  });
});

describe("切換標的", () => {
  for (const ignoreAbort of [false, true]) {
    it(`舊回應不蓋新標的（伺服器${ignoreAbort ? "不理會" : "遵守"}取消）`, async () => {
      const s = server({ "2330": metaFor("2330"), "2317": metaFor("2317") });
      s.state.ignoreAbort = ignoreAbort;
      const release = s.hold(chunkUrl("2330", "tail", "aaaaaaaa"));
      const loader = createBarsLoader({ api: s.api, cache: freshCache() });
      const r = recorder();
      const first = loader.load("2330", r.push);
      await until(() => s.requests.includes(chunkUrl("2330", "tail", "aaaaaaaa")));
      const second = loader.load("2317", r.push);
      expect(await second).toBe("complete");
      release();
      expect(await first).toBe("aborted");
      expect(r.summary()).toEqual(["meta:2330", "meta:2317", "tail:2317:4", "complete:2317:7"]);
    });
  }

  describe("主圖與比較圖共用進行中的讀取", () => {
    const pair = () => {
      const net = server({ "2330": metaFor("2330") });
      const share = createShare();
      const cache = freshCache();
      const [main, compare] = [0, 1].map(() => createBarsLoader({ api: net.api, cache, share })) as [BarsLoader, BarsLoader];
      return { net, main, compare, share };
    };

    it("同時要同一檔：meta 與兩個分塊各抓一次，兩邊都拿到完整資料", async () => {
      const { net, main, compare } = pair();
      const seen: number[] = [];
      const keep = (event: LoadEvent) => void (event.type === "complete" && seen.push(event.bars.n));
      expect(await Promise.all([main.load("2330", keep), compare.load("2330", keep)])).toEqual(["complete", "complete"]);
      expect(seen).toEqual([7, 7]);
      expect([...net.requests].sort()).toEqual([chunkUrl("2330", "hist", "bbbbbbbb"), chunkUrl("2330", "tail", "aaaaaaaa"), "/api/v2/symbols/2330/meta"].sort());
    });

    it("取消其中一個，另一個照常完成", async () => {
      const { main, compare } = pair();
      const outcomes = Promise.all([main.load("2330", () => {}), compare.load("2330", () => {})]);
      main.cancel();
      expect(await outcomes).toEqual(["aborted", "complete"]);
    });

    it("換版後重新驗證 meta，不等先前的請求", async () => {
      const { net, main, compare, share } = pair();
      const metas = () => net.requests.filter((url) => url.endsWith("/meta")).length;
      const release = net.hold("/api/v2/symbols/2330/meta");
      const first = main.load("2330", () => {});
      await until(() => metas() === 1);
      share.renew();
      const second = compare.load("2330", () => {});
      await until(() => metas() === 2);
      release();
      expect(await Promise.all([first, second])).toEqual(["complete", "complete"]);
    });
  });

  it("在事件回呼裡切換標的，舊載入不再回報", async () => {
    const s = server({ "2330": metaFor("2330"), "2317": metaFor("2317") });
    const loader = createBarsLoader({ api: s.api, cache: freshCache() });
    const r = recorder();
    let next: Promise<string> | undefined;
    const first = loader.load("2330", (event) => {
      r.push(event);
      if (event.type === "meta") next = loader.load("2317", r.push);
    });
    expect(await first).toBe("aborted");
    expect(await next).toBe("complete");
    expect(r.summary()).toEqual(["meta:2330", "meta:2317", "tail:2317:4", "complete:2317:7"]);
  });
});

describe("標的清單", () => {
  it("快取清單，離線時用快取", async () => {
    const s = server({});
    const cache = freshCache();
    expect(await loadSymbolList({ api: s.api, cache })).toMatchObject({ offline: false, list: { symbols: [] } });
    s.state.offline = true;
    expect(await loadSymbolList({ api: s.api, cache })).toMatchObject({ offline: true, list: { symbols: [] } });
  });
});
