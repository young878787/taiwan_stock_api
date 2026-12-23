import { signal } from "@preact/signals";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveQuotesResponse } from "../../../src/data";
import { createLiveFeed } from "../../../src/ui/live/feed";
import { createIntradaySource } from "../../../src/ui/live/intraday";
import { documentOf, intradayOf, quoteAt } from "./live_support";

const flush = () => vi.advanceTimersByTimeAsync(0);

describe("盤中行情的回報與接收", () => {
  const page = { visibilityState: "visible", listeners: new Set<() => void>() };
  beforeEach(() => {
    vi.useFakeTimers();
    page.visibilityState = "visible";
    vi.stubGlobal("document", {
      get visibilityState() {
        return page.visibilityState;
      },
      addEventListener: (_: string, l: () => void) => page.listeners.add(l),
      removeEventListener: (_: string, l: () => void) => page.listeners.delete(l),
    });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  const setup = (reply: LiveQuotesResponse = documentOf([quoteAt("10:21")])) => {
    const symbol = signal("");
    const api = { postLiveFocus: vi.fn(async () => reply), getLiveQuotes: vi.fn(async () => reply) };
    return { symbol, api, feed: createLiveFeed({ api, clientId: "c", symbol }) };
  };

  it("換標的立刻回報，之後每 30 秒；頁面隱藏時不報，停止後不再報", async () => {
    const { symbol, api, feed } = setup();
    const stop = feed.start();
    expect(api.postLiveFocus).not.toHaveBeenCalled();
    symbol.value = "2330";
    expect(api.postLiveFocus).toHaveBeenLastCalledWith({ client_id: "c", symbol: "2330" });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(3);
    page.visibilityState = "hidden";
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(3);
    page.visibilityState = "visible";
    page.listeners.forEach((l) => l());
    expect(api.postLiveFocus).toHaveBeenCalledTimes(4);
    stop();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(4);
    expect(page.listeners.size).toBe(0);
  });

  it("伺服器沒開盤中行情時不再回報", async () => {
    const { symbol, api, feed } = setup(documentOf([], { state: "off", as_of: null, delay_s: null }));
    const stop = feed.start();
    symbol.value = "2330";
    await vi.advanceTimersByTimeAsync(90_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(1);
    feed.want(["2317"]);
    expect(api.getLiveQuotes).not.toHaveBeenCalled();
    stop();
  });

  it("較舊的行情不蓋掉較新的；失敗不影響既有內容", async () => {
    const { api, feed, symbol } = setup();
    feed.receive(documentOf([quoteAt("10:30", { close: 105 })]));
    feed.receive(documentOf([quoteAt("10:21", { close: 103 })]));
    expect(feed.quotes.value.get("2330")?.close).toBe(105);
    api.getLiveQuotes.mockRejectedValueOnce(new Error("斷線"));
    symbol.value = "2330";
    feed.refresh();
    await flush();
    expect(feed.quotes.value.get("2330")?.close).toBe(105);
  });

  it("清單多了標的才查，連同正在看的一起", () => {
    const { api, feed, symbol } = setup();
    symbol.value = "2330";
    feed.want(["2317", "2330"]);
    feed.want(["2317"]);
    expect(api.getLiveQuotes.mock.calls).toEqual([[["2330", "2317"]]]);
  });
});

describe("分K 的載入", () => {
  const rows = intradayOf([["2026-12-23T10:15", 102, 103, 101, 102, 10]], "2026-12-23");

  it("更新最後一根；換根時重抓補上前一根的尾巴", async () => {
    const api = { getIntradayBars: vi.fn(async () => rows) };
    const onChange = vi.fn();
    const source = createIntradaySource({ api, onChange });
    source.open("2330");
    expect(source.state.value).toBe("loading");
    await vi.waitFor(() => expect(source.state.value).toBe("ready"));
    source.receive(quoteAt("10:21"));
    expect(onChange.mock.lastCall?.[0].close).toEqual([103]);
    expect(api.getIntradayBars).toHaveBeenCalledTimes(1);
    source.receive(quoteAt("10:31"));
    expect(onChange.mock.lastCall?.[0].time).toEqual(["2026-12-23T10:15", "2026-12-23T10:30"]);
    expect(api.getIntradayBars).toHaveBeenCalledTimes(2);
    source.receive(quoteAt("10:32", { symbol: "2317" }));
    expect(api.getIntradayBars).toHaveBeenCalledTimes(2);
  });

  it("沒有收錄、失敗與重試、離開分K", async () => {
    const api = { getIntradayBars: vi.fn(async () => intradayOf([])) };
    const onChange = vi.fn();
    const source = createIntradaySource({ api, onChange });
    source.open("2330");
    await vi.waitFor(() => expect(source.state.value).toBe("empty"));
    api.getIntradayBars.mockRejectedValueOnce(new Error("斷線"));
    source.open("2317");
    await vi.waitFor(() => expect(source.state.value).toBe("error"));
    api.getIntradayBars.mockResolvedValueOnce(rows);
    source.refresh();
    await vi.waitFor(() => expect(source.state.value).toBe("ready"));
    source.open(null);
    expect(source.state.value).toBe("idle");
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("換標的後，前一檔較晚回來的資料不採用", async () => {
    let release: (value: typeof rows) => void = () => {};
    const api = { getIntradayBars: vi.fn((code: string) => (code === "2330" ? new Promise<typeof rows>((r) => (release = r)) : Promise.resolve(intradayOf([])))) };
    const onChange = vi.fn();
    const source = createIntradaySource({ api, onChange });
    source.open("2330");
    source.open("2317");
    release(rows);
    await vi.waitFor(() => expect(source.state.value).toBe("empty"));
    expect(onChange.mock.calls.every(([columns]) => columns === null || columns.time.length === 0)).toBe(true);
  });
});
