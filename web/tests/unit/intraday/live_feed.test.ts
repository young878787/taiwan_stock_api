import { batch, signal } from "@preact/signals";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveFocusRequest, LiveQuotesResponse } from "../../../src/data";
import { createLiveFeed } from "../../../src/ui/live/feed";
import { createIntradaySource } from "../../../src/ui/live/intraday";
import { documentOf, intradayOf, quoteAt } from "./live_support";

const flush = () => vi.advanceTimersByTimeAsync(0);

describe("盤中行情的回報與接收", () => {
  const page = { visibilityState: "visible", listeners: new Map<string, Set<() => void>>() };
  const fire = (event: string) => page.listeners.get(event)?.forEach((l) => l());
  beforeEach(() => {
    vi.useFakeTimers();
    page.visibilityState = "visible";
    page.listeners.clear();
    vi.stubGlobal("document", {
      get visibilityState() {
        return page.visibilityState;
      },
      addEventListener: (event: string, l: () => void) => page.listeners.set(event, (page.listeners.get(event) ?? new Set()).add(l)),
      removeEventListener: (event: string, l: () => void) => page.listeners.get(event)?.delete(l),
    });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  /** 推送已連上的看盤頁。 */
  const setup = (reply: LiveQuotesResponse = documentOf([quoteAt("10:21")])) => {
    const [symbol, watchlist, active] = [signal(""), signal<string | null>(null), signal(true)];
    const api = {
      postLiveFocus: vi.fn<(focus: LiveFocusRequest) => Promise<LiveQuotesResponse>>(async () => reply),
      getLiveQuotes: vi.fn<(codes: readonly string[]) => Promise<LiveQuotesResponse>>(async () => reply),
    };
    const feed = createLiveFeed({ api, clientId: "c", symbol, watchlist, active });
    const focused = () => api.postLiveFocus.mock.calls.map(([focus]) => focus);
    const asked = () => api.getLiveQuotes.mock.calls.map(([codes]) => codes);
    return { symbol, watchlist, active, api, feed, focused, asked };
  };
  const show = (visible: boolean) => {
    page.visibilityState = visible ? "visible" : "hidden";
    fire("visibilitychange");
  };

  it("換標的立刻回報，之後每 30 秒；停止後不再報", async () => {
    const { symbol, api, feed } = setup();
    const stop = feed.start();
    feed.connected();
    await flush();
    expect(api.postLiveFocus).not.toHaveBeenCalled();
    symbol.value = "2330";
    await flush();
    expect(api.postLiveFocus.mock.lastCall?.[0]).toEqual({ client_id: "c", symbol: "2330" });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(3);
    stop();
    symbol.value = "2317";
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(3);
    expect([...page.listeners.values()].every((l) => l.size === 0)).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("隱藏 90 秒沒有任何請求；回前景立刻續訂一次", async () => {
    const { symbol, api, feed } = setup();
    feed.start();
    symbol.value = "2330";
    feed.connected();
    await flush();
    show(false);
    const before = api.postLiveFocus.mock.calls.length;
    await vi.advanceTimersByTimeAsync(90_000);
    feed.connected(); // 隱藏時推送重連：先不讀
    feed.want(["2317"]);
    await flush();
    expect([api.postLiveFocus.mock.calls.length, api.getLiveQuotes.mock.calls.length]).toEqual([before, 0]);
    show(true);
    await flush();
    expect(api.postLiveFocus).toHaveBeenCalledTimes(before + 1);
    expect(api.getLiveQuotes.mock.calls.map(([codes]) => codes)).toEqual([["2317"]]); // 補讀缺口
  });

  it("離開看盤頁就停止續訂，回來再開始", async () => {
    const { symbol, active, api, feed } = setup();
    feed.start();
    symbol.value = "2330";
    feed.connected();
    await flush();
    active.value = false;
    await vi.advanceTimersByTimeAsync(90_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(1);
    active.value = true;
    await flush();
    expect(api.postLiveFocus).toHaveBeenCalledTimes(2);
  });

  describe("沒有動作 30 分鐘就停", () => {
    const MINUTE = 60_000;
    const opened = async () => {
      const world = setup();
      world.symbol.value = "2330";
      world.feed.start();
      world.feed.connected();
      await flush();
      return { ...world, sent: () => world.api.postLiveFocus.mock.calls.length };
    };

    it("29 分鐘仍每 30 秒續期；滿 30 分鐘後不再有任何請求", async () => {
      const { feed, api, sent, symbol } = await opened();
      await vi.advanceTimersByTimeAsync(29 * MINUTE);
      expect([sent(), feed.idle.value]).toEqual([1 + 58, false]);
      await vi.advanceTimersByTimeAsync(MINUTE);
      expect(feed.idle.value).toBe(true);
      const before = sent();
      symbol.value = "2317"; // 不是使用者動作造成的切換也不續期
      feed.want(["2303"]);
      feed.connected();
      await vi.advanceTimersByTimeAsync(120 * MINUTE);
      expect([sent(), api.getLiveQuotes.mock.calls.length]).toEqual([before, 0]);
    });

    it.each(["pointermove", "pointerdown", "wheel", "touchmove", "keydown"])("%s 立刻恢復續期並補讀清單", async (action) => {
      const { feed, sent, asked, focused } = await opened();
      await vi.advanceTimersByTimeAsync(40 * MINUTE);
      feed.want(["2317"]);
      const before = sent();
      fire(action);
      await flush();
      expect([sent(), feed.idle.value, asked()]).toEqual([before + 1, false, [["2317"]]]);
      expect(focused().at(-1)?.symbol).toBe("2330");
      await vi.advanceTimersByTimeAsync(29 * MINUTE);
      expect(sent()).toBe(before + 1 + 58);
      await vi.advanceTimersByTimeAsync(10 * MINUTE);
      expect([feed.idle.value, sent() <= before + 1 + 60]).toEqual([true, true]);
    });

    it("從最後一次動作起算；有動作時不多送", async () => {
      const { feed, sent } = await opened();
      await vi.advanceTimersByTimeAsync(20 * MINUTE);
      for (let i = 0; i < 100; i++) fire("pointermove");
      await flush();
      expect(sent()).toBe(1 + 40);
      await vi.advanceTimersByTimeAsync(29 * MINUTE);
      expect([sent(), feed.idle.value]).toEqual([1 + 98, false]);
      await vi.advanceTimersByTimeAsync(MINUTE);
      expect(feed.idle.value).toBe(true);
    });

    it("隱藏很久後回到前景算有動作，立刻續期一次", async () => {
      const { feed, sent } = await opened();
      show(false);
      await vi.advanceTimersByTimeAsync(60 * MINUTE);
      expect([sent(), feed.idle.value]).toEqual([1, true]);
      show(true);
      await flush();
      expect([sent(), feed.idle.value]).toEqual([2, false]);
    });

    it("停下時正在送的回報回來後，不再排下一次", async () => {
      const { api, sent } = await opened();
      await vi.advanceTimersByTimeAsync(29 * MINUTE);
      let release = () => {};
      api.postLiveFocus.mockImplementationOnce(() => new Promise((resolve) => (release = () => resolve(documentOf([])))));
      await vi.advanceTimersByTimeAsync(5 * MINUTE);
      const before = sent();
      release();
      await vi.advanceTimersByTimeAsync(5 * MINUTE);
      expect(sent()).toBe(before);
    });
  });

  it("切股、切清單與定時回報同時發生只送最新一次", async () => {
    const { symbol, watchlist, feed, focused } = setup();
    feed.start();
    symbol.value = "2330";
    feed.connected();
    await vi.advanceTimersByTimeAsync(29_999);
    vi.advanceTimersByTime(1);
    symbol.value = "2317";
    watchlist.value = "w1";
    symbol.value = "2303";
    await flush();
    expect(focused()).toEqual([{ client_id: "c", symbol: "2330" }, { client_id: "c", symbol: "2303", watchlist_id: "w1" }]);
  });

  it("前一次還沒回來就切換：等它結束才送最新的，不會被舊的蓋掉", async () => {
    const { symbol, api, feed, focused } = setup();
    let release = () => {};
    api.postLiveFocus.mockImplementationOnce(() => new Promise((resolve) => (release = () => resolve(documentOf([])))));
    feed.start();
    symbol.value = "2330";
    feed.connected();
    await flush();
    for (const code of ["2317", "2303", "1101"]) {
      symbol.value = code;
      await flush();
    }
    expect(focused()).toHaveLength(1);
    release();
    await flush();
    expect(focused().map((f) => f.symbol)).toEqual(["2330", "1101"]);
  });

  it("伺服器沒開盤中行情時不再回報", async () => {
    const { symbol, api, feed } = setup(documentOf([], { state: "off", as_of: null, delay_s: null }));
    const stop = feed.start();
    symbol.value = "2330";
    await vi.advanceTimersByTimeAsync(90_000);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(1);
    feed.want(["2317"]);
    await flush();
    expect(api.getLiveQuotes).not.toHaveBeenCalled();
    stop();
  });

  it("較舊的行情不蓋掉較新的；失敗不影響既有內容", async () => {
    const { api, feed, symbol } = setup();
    feed.receive(documentOf([quoteAt("10:30", { close: 105 })]));
    feed.receive(documentOf([quoteAt("10:21", { close: 103 })]));
    expect(feed.quotes.value.get("2330")?.close).toBe(105);
    api.postLiveFocus.mockRejectedValueOnce(new Error("斷線"));
    symbol.value = "2330";
    feed.connected();
    await flush();
    expect(feed.quotes.value.get("2330")?.close).toBe(105);
  });

  it("個股的涵蓋時間只往前走；舊伺服器沒有這個欄位", () => {
    const { feed } = setup();
    feed.receive(documentOf([]));
    expect(feed.covered.value).toBeNull();
    const covered = (clock: string) => ({ ...documentOf([]), covered: { "2330": `2026-12-23T${clock}+08:00` } });
    feed.receive(covered("10:21:05"));
    feed.receive(covered("10:20:00"));
    expect(feed.covered.value?.get("2330")).toBe("2026-12-23T10:21:05+08:00");
  });

  it("清單只讀新增且還沒讀過的，正在看的那檔由回報帶回", async () => {
    const { feed, symbol, asked } = setup();
    feed.start();
    symbol.value = "2330";
    feed.connected();
    feed.want(["2317", "2330"]);
    await flush();
    expect(asked()).toEqual([["2317"]]);
    feed.want(["2330"]);
    feed.want(["2317", "2303", "2330"]);
    await flush();
    expect(asked()).toEqual([["2317"], ["2303"]]);
    symbol.value = "2317"; // 已讀過，只換訂閱
    await flush();
    expect(asked()).toHaveLength(2);
  });

  it("切股時清單在回報排入前就更新：新標的仍只由回報帶回", async () => {
    const { symbol, feed, focused, asked } = setup();
    symbol.value = "2330";
    feed.start();
    feed.connected();
    await flush();
    batch(() => {
      symbol.value = "6488";
      feed.want(["2330", "6488"]);
    });
    await flush();
    expect(focused().map((focus) => focus.symbol)).toEqual(["2330", "6488"]);
    expect(asked()).toEqual([]);
  });

  it("超過 100 檔的清單分批讀完", async () => {
    const { feed, symbol, asked } = setup();
    symbol.value = "2330";
    feed.connected();
    feed.want(Array.from({ length: 230 }, (_, i) => `${1000 + i}`));
    await flush();
    expect(asked().map((codes) => codes.length)).toEqual([100, 100, 30]);
  });

  it("推送重連後補讀一次；重連前送出的讀取不算數", async () => {
    const { api, feed, symbol, asked, focused } = setup();
    feed.start();
    symbol.value = "2330";
    feed.connected();
    feed.want(["2317"]);
    await flush();
    let release = () => {};
    api.getLiveQuotes.mockImplementationOnce(() => new Promise((resolve) => (release = () => resolve(documentOf([])))));
    feed.want(["2317", "2303"]);
    await flush();
    feed.connected();
    release();
    await flush();
    expect(asked()).toEqual([["2317"], ["2303"], ["2317", "2303"]]);
    expect(focused()).toHaveLength(2); // 伺服器可能剛重啟，重新訂閱
  });

  it("等不到推送連上（由別的分頁持有）也會開始", async () => {
    const { feed, symbol, api, asked } = setup();
    feed.start();
    symbol.value = "2330";
    feed.want(["2317"]);
    await flush();
    expect(api.postLiveFocus).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(300);
    expect(api.postLiveFocus).toHaveBeenCalledTimes(1);
    expect(asked()).toEqual([["2317"]]);
  });

  it("讀取失敗留到下次回報再補", async () => {
    const { api, feed, symbol, asked } = setup();
    feed.start();
    symbol.value = "2330";
    feed.connected();
    await flush();
    api.getLiveQuotes.mockRejectedValueOnce(new Error("斷線"));
    feed.want(["2317"]);
    await vi.advanceTimersByTimeAsync(29_000);
    expect(asked()).toEqual([["2317"]]);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(asked()).toEqual([["2317"], ["2317"]]);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(asked()).toHaveLength(2);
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
