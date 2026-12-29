import { describe, expect, it } from "vitest";

import { lastKeyOf, SESSION_MIN } from "../../../src/chart/model/intraday";
import { buildBars, buildIntradayBars, changedFrom } from "../../../src/chart/model/series";
import type { BarColumns, LiveQuote, SymbolMeta } from "../../../src/data";
import type { ChartBar } from "../../../src/chart/port";
import { quoteOf } from "../../../src/ui/format/quote";
import { liveText } from "../../../src/ui/live/badge";
import { mergeLiveBar, overlayQuotes, withToday } from "../../../src/ui/live/today";
import { dailyOf, documentOf, intradayOf, metaOf, quoteAt } from "./live_support";

const columns = dailyOf([["2026-12-21", 98], ["2026-12-22", 100]]);
const meta = metaOf("2026-12-22");

/** 併得進去的情況。 */
function merged(source: BarColumns, info: SymbolMeta, quote: LiveQuote) {
  const next = withToday(source, info, quote);
  if (!next) throw new Error("沒有併入今天");
  return next;
}

describe("日K 併入今天", () => {
  it("加上今天一根，量標暫值，庫內資料不變", () => {
    const next = merged(columns, meta, quoteAt("10:21"));
    expect(next.bars.n).toBe(3);
    expect(next.meta.provisional_volume_date).toBe("2026-12-23");
    expect(quoteOf(next.bars, next.meta)).toMatchObject({ date: "2026-12-23", open: 101, high: 104, low: 100, close: 103, base: 100, change: 3, volumeShares: 500_000, turnoverTwd: null });
    expect(columns.n).toBe(2);
    expect(meta.provisional_volume_date).toBeNull();
  });

  it.each([
    ["還沒開盤成交", { open: null, high: null, low: null, close: null }],
    ["庫內沒有前一交易日", { prev_close: null }],
    ["庫內最後一根不是前一交易日", { prev_close: 99.5 }],
    ["當天已入庫", { date: "2026-12-22" }],
  ])("%s：維持庫內資料", (_, changes) => expect(withToday(columns, meta, quoteAt("10:21", changes))).toBeNull());

  it("除權息日以參考價為基準，前復權一併換算；官方事件已入庫就不重複", () => {
    const ex = quoteAt("10:21", { base: 96, open: 96, high: 98, low: 95, close: 97 });
    const next = merged(columns, meta, ex);
    expect(quoteOf(next.bars, next.meta)).toMatchObject({ base: 96, change: 1, exDividend: true });
    const forward = buildBars(next.bars, next.meta, "forward", "1d");
    expect(forward.map((b) => Number(b.close.toFixed(4)))).toEqual([98 * 0.96, 96, 97]);
    const official = { ex_date: "2026-12-23", kind: "cash_dividend" as never, prev_close: 100, ref_price: 96 };
    expect(withToday(columns, metaOf("2026-12-22", [official]), ex)?.meta.adjust_events).toEqual([official]);
  });
});

describe("分K", () => {
  const base = intradayOf([
    ["2026-12-22T13:00", 100, 101, 99, 100, 10],
    ["2026-12-22T13:15", 100, 100, 99, 99, 20],
    ["2026-12-23T09:00", 102, 105, 101, 104, 30],
    ["2026-12-23T09:15", 104, 104, 100, 101, 40, false],
    ["2026-12-23T09:30", 101, 103, 101, 102, 50],
    ["2026-12-23T10:00", 102, 106, 102, 105, 60],
  ], "2026-12-23");

  it("合成 1 小時與 4 小時：開高低收、量、缺漏", () => {
    const hour = buildIntradayBars(base.columns, [], "none", "1h");
    expect(hour.map((b) => [b.date.slice(5), b.open, b.high, b.low, b.close, b.volumeShares, b.incomplete ?? false])).toEqual([
      ["12-22T13:00", 100, 101, 99, 99, 30, false],
      ["12-23T09:00", 102, 105, 100, 102, 120, true],
      ["12-23T10:00", 102, 106, 102, 105, 60, false],
    ]);
    expect(buildIntradayBars(base.columns, [], "none", "4h").map((b) => [b.date.slice(5), b.volumeShares])).toEqual([["12-22T13:00", 30], ["12-23T09:00", 180]]);
  });

  it("前復權依日期換算，除權息當天起不動", () => {
    const events = [{ ex_date: "2026-12-23", prev_close: 100, ref_price: 90 }];
    const bars = buildIntradayBars(base.columns, events, "forward", "15m");
    expect(bars[0]?.close).toBeCloseTo(90);
    expect(bars[2]?.close).toBe(104);
  });

  it("推送：同一根取代、新的一根接上、舊的與已核對的不動", () => {
    const bar = { time: "2026-12-23T10:00", open: 102, high: 107, low: 102, close: 107, volume_shares: 70, complete: true };
    const replaced = mergeLiveBar(base, quoteAt("10:05", { bar }));
    expect(replaced.columns.time).toHaveLength(6);
    expect(replaced.columns.close.at(-1)).toBe(107);
    expect(mergeLiveBar(replaced, quoteAt("10:06", { bar }))).toBe(replaced);
    expect(mergeLiveBar(base, quoteAt("10:16")).columns.time.at(-1)).toBe("2026-12-23T10:15");
    expect(mergeLiveBar(base, quoteAt("09:35"))).toBe(base);
    expect(mergeLiveBar(base, quoteAt("10:16", { bar: null }))).toBe(base);
    const settled = { ...base, live_date: null };
    expect(mergeLiveBar(settled, quoteAt("10:16"))).toBe(settled);
    expect(mergeLiveBar(intradayOf([]), quoteAt("09:03")).columns.time).toEqual(["2026-12-23T09:00"]);
  });

  it("只有尾端變動時才逐根更新", () => {
    const before = buildIntradayBars(base.columns, [], "none", "15m");
    const edited = (i: number) => before.map((b, k) => (k === i ? { ...b, close: b.close + 1 } : b));
    const added = { ...(before[5] as ChartBar), date: "2026-12-23T10:15", firstDate: "2026-12-23T10:15" };
    expect(changedFrom(before, edited(5))).toBe(5);
    expect(changedFrom(before, [...before, added])).toBe(6);
    expect(changedFrom(before, [...edited(5), added])).toBe(5);
    expect(changedFrom(before, before.map((b) => ({ ...b })))).toBe(6);
    expect(changedFrom(before, edited(2))).toBeNull();
    expect(changedFrom(before, before.slice(1))).toBeNull();
    expect(changedFrom([], before)).toBeNull();
    // 週K 換日：最後一根的日期變了
    expect(changedFrom(before, [...before.slice(0, 5), added])).toBeNull();
  });

  it("切換週期時對齊那根的結尾", () => {
    expect(lastKeyOf("2026-12-22", SESSION_MIN, "15m")).toBe("2026-12-22T13:15");
    expect(lastKeyOf("2026-12-22T09:00", 240, "15m")).toBe("2026-12-22T12:45");
    expect(lastKeyOf("2026-12-22T10:30", 15, "4h")).toBe("2026-12-22T09:00");
    expect(lastKeyOf("2026-12-22T10:30", 15, "1d")).toBe("2026-12-22");
  });
});

describe("清單與狀態", () => {
  it("盤中行情蓋過較舊的收盤，收盤入庫後不再蓋", () => {
    const item = { symbol: "2330", date: "2026-12-22", close: 100, base: 98, change: 2, change_pct: 2.04, volume_shares: 1, avg_volume_30d_shares: 9, ex_dividend: false, provisional: false };
    const live = new Map([["2330", quoteAt("10:21")], ["1101", quoteAt("10:21", { symbol: "1101", close: null })]]);
    const merged = overlayQuotes(new Map([["2330", item]]), live);
    expect(merged.get("2330")).toMatchObject({ date: "2026-12-23", close: 103, base: 100, change: 3, avg_volume_30d_shares: 9, provisional: true, liveAt: "10:21" });
    expect(merged.has("1101")).toBe(false);
    // 收盤後才打開：只有報價、沒有當下的 K 棒
    expect(overlayQuotes(new Map([["2330", item]]), new Map([["2330", quoteAt("13:30", { bar: null })]])).get("2330")).toMatchObject({ close: 103, change: 3, liveAt: "13:30" });
    const settled = new Map([["2330", { ...item, date: "2026-12-23" }]]);
    expect(overlayQuotes(settled, live).get("2330")?.liveAt).toBeUndefined();
  });

  it("狀態文字：推送停了，落後秒數仍繼續往上數", () => {
    const at = (changes: object, now = 1000) => liveText({ ...documentOf([], changes).status, receivedAt: 1000 }, now);
    expect(at({})?.text).toBe("行情即時");
    expect(at({}, 31_000)?.text).toBe("行情延遲 35 秒");
    expect(at({ state: "delayed", delay_s: 48 })?.text).toBe("行情延遲 48 秒");
    expect(at({ state: "closed" })?.text).toBe("行情已收盤");
    expect(at({ state: "down", reason: "daily_limit" })).toMatchObject({ text: "行情中斷", tone: "warn", hint: "已達每日請求上限，明天恢復；最近一份行情 10:21" });
    expect(at({ state: "off", as_of: null, delay_s: null })).toBeNull();
  });

  it("狀態文字：太久沒動作先說已暫停；沒開盤中行情時仍不顯示", () => {
    const at = (changes: object) => liveText({ ...documentOf([], changes).status, receivedAt: 0 }, 0, null, undefined, true)?.text;
    for (const changes of [{}, { state: "delayed", delay_s: 48 }, { state: "down", reason: "failures" }, { state: "closed" }])
      expect(at(changes)).toBe("已暫停更新，動一下就恢復");
    expect(at({ state: "off", as_of: null, delay_s: null })).toBeUndefined();
  });

  it("只說正在看的那一檔：別檔的新時間不代替，沒有成交也不算斷線", () => {
    const { status } = documentOf([]); // 服務確認到 10:21:05，落後 5 秒
    const at = (covered: string | null, clock?: string) =>
      liveText({ ...status, receivedAt: 0 }, 0, covered && `2026-12-23T${covered}+08:00`, clock && `2026-12-23T${clock}+08:00`);
    expect(at("10:21:05", "09:40:00")).toEqual({ text: "行情即時", tone: "ok", hint: "這一檔確認到 10:21；最近變動 09:40" });
    expect(at("10:20:05")).toMatchObject({ text: "行情延遲 65 秒", tone: "warn" });
    expect(at("09:21:05")?.text).toBe("行情延遲 60 分鐘");
    expect(at(null)?.text).toBe("行情更新中");
    expect(liveText({ ...status, state: "down", reason: "starting", receivedAt: 0 }, 0)?.text).toBe("行情更新中");
    expect(liveText({ ...status, state: "down", reason: "failures", receivedAt: 0 }, 0, null)?.text).toBe("行情中斷");
  });
});
