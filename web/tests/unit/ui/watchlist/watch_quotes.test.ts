import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

import type { QuotesResponse } from "../../../../src/data";
import { isoToDays, type BarColumns } from "../../../../src/data/columns";
import { MISSING_PRICE } from "../../../../src/data/kbr1";
import { quoteOf } from "../../../../src/ui/format/quote";
import { createQuotes } from "../../../../src/ui/watchlist/quotes";

interface Case {
  name: string;
  columns: { date: string[]; close: (number | null)[]; volume_shares: (number | null)[] };
  adjust_events: { ex_date: string; prev_close: number; ref_price: number; kind: "cash_dividend" }[];
  expected: Omit<QuotesResponse["quotes"][number], "symbol" | "provisional">;
}
const { cases } = JSON.parse(readFileSync(new URL("../../../../../contracts/fixtures/quotes/daily_quotes.json", import.meta.url), "utf-8")) as { cases: Case[] };

function columnsOf({ date, close, volume_shares }: Case["columns"]): BarColumns {
  const price = Int32Array.from(close, (c) => (c === null ? MISSING_PRICE : Math.round(c * 100)));
  return {
    n: date.length, priceScale: 100, date: Int32Array.from(date, isoToDays), open: price, high: price, low: price, close: price,
    volumeShares: Float64Array.from(volume_shares, (v) => v ?? NaN), turnoverTwd: Float64Array.from(date, () => NaN),
  };
}

describe("黃金樣本：與後端 quotes 端點同一份", () => {
  it.each(cases.map((c) => [c.name, c] as const))("%s", (_, c) => {
    const quote = quoteOf(columnsOf(c.columns), { tick_rule: "stock", adjust_events: c.adjust_events });
    const { expected } = c;
    expect(quote).toMatchObject({
      date: expected.date, close: expected.close, base: expected.base, change: expected.change,
      volumeShares: expected.volume_shares, avgVolume30dShares: expected.avg_volume_30d_shares, exDividend: expected.ex_dividend,
    });
    if (expected.change_pct === null) expect(quote?.changePct).toBeNull();
    else expect(quote?.changePct).toBeCloseTo(expected.change_pct, 10);
  });
});

describe("清單行情的更新時機", () => {
  const setup = () => {
    const state = { version: "2026-12-17+00000001", now: 0, fail: false };
    const getQuotes = vi.fn(async (symbols: readonly string[]): Promise<QuotesResponse> => {
      if (state.fail) throw new Error("offline");
      const known = symbols.filter((s) => s !== "9999");
      return {
        schema_version: 1, data_version: state.version, missing: symbols.filter((s) => s === "9999"),
        quotes: known.map((symbol) => ({
          symbol, date: state.version.slice(0, 10), close: 10, base: 10, change: 0, change_pct: 0,
          volume_shares: 0, avg_volume_30d_shares: null, ex_dividend: false, provisional: false,
        })),
      };
    });
    const store = createQuotes({ api: { getQuotes }, now: () => state.now });
    return { state, store, asked: () => getQuotes.mock.calls.map(([symbols]) => symbols.join(",")) };
  };
  const settle = () => new Promise((resolve) => setTimeout(resolve));

  it("只查沒查過的；查無的代碼不重複問", async () => {
    const { store, asked } = setup();
    store.want(["2330", "9999"]);
    await settle();
    store.want(["2330", "9999", "2317"]);
    await settle();
    store.want(["2317", "9999"]);
    await settle();
    expect(asked()).toEqual(["2330,9999", "2317"]);
    expect([...store.items.value.keys()]).toEqual(["2330", "2317"]);
  });

  it("切回分頁 10 秒內不重查；資料版本變了整份重查一次", async () => {
    const { state, store, asked } = setup();
    store.want(["2330", "2317"]);
    await settle();
    store.settle("2026-12-17+00000001", false);
    store.settle(state.version, true);
    state.now = 60_000;
    store.settle(state.version, true);
    await settle();
    state.version = "2026-12-18+00000002";
    store.settle(state.version, true); // 回前景、恢復與換版同一輪：不受 10 秒限制，也只查一次
    store.settle(state.version, false);
    await settle();
    expect(asked()).toHaveLength(3);
    expect(store.items.value.get("2317")?.date).toBe("2026-12-18");
  });

  it("加一檔時發現伺服器換版：其餘一起補查，不混用兩天的行情", async () => {
    const { state, store, asked } = setup();
    store.want(["2330"]);
    await settle();
    state.version = "2026-12-18+00000002";
    store.want(["2330", "2317"]);
    await settle();
    expect(asked()).toEqual(["2330", "2317", "2330"]);
    expect([...store.items.value.values()].map((q) => q.date)).toEqual(["2026-12-18", "2026-12-18"]);
  });

  it("失敗時保留舊行情並標示；恢復時立即重查", async () => {
    const { state, store } = setup();
    store.want(["2330"]);
    await settle();
    state.fail = true;
    state.now = 60_000;
    store.settle(state.version, true);
    await settle();
    expect(store.failed.value).toBe(true);
    expect(store.items.value.has("2330")).toBe(true);
    state.fail = false;
    store.settle(state.version, true);
    await settle();
    expect(store.failed.value).toBe(false);
  });

  it("換版時還在路上的那次重新讀；第一次得知版本不算換版", async () => {
    const { state, store, asked } = setup();
    store.want(["2330"]);
    store.settle(state.version, false);
    await settle();
    expect(asked()).toEqual(["2330"]);
    store.want(["2330", "2317"]);
    state.version = "2026-12-18+00000002";
    store.settle(state.version, false);
    await settle();
    expect(asked()).toEqual(["2330", "2317", "2330,2317"]);
    expect([...store.items.value.values()].map((q) => q.date)).toEqual(["2026-12-18", "2026-12-18"]);
  });

  it("版本沒變、超過間隔後切回分頁：重讀一次，才拿得到更正後的暫定標記", async () => {
    const { state, store, asked } = setup();
    store.want(["2330"]);
    await settle();
    store.settle(state.version, false);
    state.now = 60_000;
    store.settle(state.version, false);
    expect(asked()).toHaveLength(1);
    store.settle(state.version, true);
    expect(asked()).toHaveLength(2);
  });
});
