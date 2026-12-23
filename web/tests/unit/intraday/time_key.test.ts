import { describe, expect, it } from "vitest";

import { axisText } from "../../../src/chart/model/axis_text";
import { fromDisplay, itemProblem, toDisplay, type AnchorContext } from "../../../src/chart/model/drawing/drawings";
import { placeEvents } from "../../../src/chart/model/extras/events";
import { barMinute, dayOf, pointKey, pointTime, sessionKey, sessionMinute, slotKey, slotOf, type IntradayInterval } from "../../../src/chart/model/intraday";
import { placeMarkers } from "../../../src/chart/model/markers";
import { barTimestamp } from "../../../src/chart/model/series";
import { createTimeline } from "../../../src/chart/model/timeline";
import type { ChartBar, ChartInterval } from "../../../src/chart/port";
import type { DrawingPoint } from "../../../src/data";
import { describe as summary } from "../../../src/ui/drawing/tools";
import { editPoint } from "../../../src/ui/drawing/points";

const PER_DAY: Record<IntradayInterval, number> = { "15m": 18, "1h": 5, "4h": 2 };
const intervals = Object.keys(PER_DAY) as IntradayInterval[];
/** 每天的全部格子。 */
const keysOf = (days: readonly string[], interval: IntradayInterval): string[] =>
  days.flatMap((day) => Array.from({ length: PER_DAY[interval] }, (_, i) => sessionKey(day, i * { "15m": 15, "1h": 60, "4h": 240 }[interval])));
const DAYS = ["2026-12-21", "2026-12-22", "2026-12-23"]; // 週一～週三
const context = (keys: readonly string[], interval: ChartInterval): AnchorContext => ({
  timeline: createTimeline(keys, interval),
  interval,
  adjust: "none",
  events: [],
  tickRule: "stock",
});
const bar = (date: string): ChartBar => ({ date, firstDate: date, open: 10, high: 12, low: 9, close: 11, volumeShares: 1000, turnoverTwd: NaN, provisional: false });

describe("時段與格子", () => {
  it("一天的第一根與最後一根", () => {
    expect(keysOf(["2026-12-23"], "15m").at(-1)).toBe("2026-12-23T13:15");
    expect(keysOf(["2026-12-23"], "1h")).toEqual(["09", "10", "11", "12", "13"].map((h) => `2026-12-23T${h}:00`));
    expect(keysOf(["2026-12-23"], "4h")).toEqual(["2026-12-23T09:00", "2026-12-23T13:00"]);
  });

  it.each(intervals)("%s 的格號遞增、可換回時間鍵，週五接週一", (interval) => {
    const keys = keysOf(["2026-12-24", "2026-12-25", "2026-12-28"], interval);
    const slots = keys.map((key) => slotOf(key, interval));
    slots.forEach((slot, i) => {
      expect(slot).toBe((slots[0] as number) + i);
      expect(slotKey(slot, interval)).toBe(keys[i]);
    });
  });

  it("收盤撮合落在最後一根", () => {
    expect(sessionMinute("2026-12-23T13:30")).toBe(269);
    expect(barMinute(269, "15m")).toBe(255);
    expect(barMinute(269, "4h")).toBe(240);
  });

  it("錨點只有在分K 才看時刻", () => {
    expect(pointKey({ time: "2026-12-23", clock: "10:15" }, "15m")).toBe("2026-12-23T10:15");
    expect(pointKey({ time: "2026-12-23", clock: "10:15" }, "1d")).toBe("2026-12-23");
    expect(pointTime("2026-12-23T10:15")).toEqual({ time: "2026-12-23", clock: "10:15" });
    expect(pointTime("2026-12-23")).toEqual({ time: "2026-12-23" });
  });
});

describe("分K 時間軸", () => {
  it.each(intervals)("%s：範圍內外都能來回換算", (interval) => {
    const keys = keysOf(DAYS, interval);
    const timeline = createTimeline(keys, interval);
    for (let i = -7; i < keys.length + 40; i++) expect(timeline.indexOf(timeline.dateAt(i))).toBe(i);
    expect(timeline.dateAt(keys.length)).toBe("2026-12-24T09:00");
    expect(timeline.dateAt(keys.length + PER_DAY[interval] * 2)).toBe("2026-12-28T09:00"); // 跳過週末
  });

  it("沒收錄的日子不占位置；缺開頭的那天取當天第一根", () => {
    const keys = [...keysOf(["2026-12-21"], "15m"), ...keysOf(["2026-12-23"], "15m").slice(4)];
    const timeline = createTimeline(keys, "15m");
    expect(timeline.indexOf("2026-12-22T10:00")).toBe(17);
    expect(timeline.indexOf("2026-12-23")).toBe(18);
    expect(timeline.indexOf("2026-12-23T09:00")).toBe(18);
    expect(dayOf(timeline.dateAt(18))).toBe("2026-12-23");
  });

  it("函式庫往後外插的時間戳換回下一個交易時段", () => {
    const keys = keysOf(DAYS, "15m");
    const timeline = createTimeline(keys, "15m");
    const last = barTimestamp(keys.at(-1) as string);
    expect(timeline.dateOfTimestamp(last)).toBe("2026-12-23T13:15");
    expect(timeline.dateOfTimestamp(last + 15 * 60_000)).toBe("2026-12-24T09:00");
    expect(timeline.dateOfTimestamp(last + 16 * 60_000 * 15)).toBe("2026-12-24T12:45");
  });

  it("軸上的文字", () => {
    expect(axisText("2026-12-23T10:15", "HH:mm")).toBe("10:15");
    expect(axisText("2026-12-23T09:00", "HH:mm")).toBe("12-23");
    expect(axisText("2026-12-23T10:15", "YYYY-MM-DD HH:mm")).toBe("2026-12-23 10:15");
    expect(axisText("2026-12-23", "YYYY-MM-DD HH:mm")).toBe("2026-12-23");
    expect(axisText("2026-12-23", "HH:mm")).toBe("12-23");
  });
});

describe("線條跨週期", () => {
  const point: DrawingPoint = { time: "2026-12-22", clock: "10:45", price_raw: 100 };

  it("同一個錨點在各週期落在包含它的那根", () => {
    const at = (interval: IntradayInterval) => toDisplay([point], context(keysOf(DAYS, interval), interval))[0]?.dataIndex;
    expect([at("15m"), at("1h"), at("4h")]).toEqual([18 + 7, 5 + 1, 2]);
    expect(toDisplay([point], context(DAYS, "1d"))[0]?.dataIndex).toBe(1);
  });

  it("日 K 上畫的在分K 是當日第一根", () => {
    expect(toDisplay([{ time: "2026-12-22", price_raw: 100 }], context(keysOf(DAYS, "15m"), "15m"))[0]?.dataIndex).toBe(18);
  });

  it("分K 上移動後記下時刻；只上下移動時保留原時刻", () => {
    const ctx = context(keysOf(DAYS, "1h"), "1h");
    const line: DrawingPoint[] = [point, { time: "2026-12-23", clock: "09:30", price_raw: 105 }];
    const placed = toDisplay(line, ctx);
    const moved = placed.map((p, i) => (i === 0 ? { ...p, value: 101 } : { ...p, dataIndex: p.dataIndex + 2 }));
    expect(fromDisplay("trend_line", moved, placed, line, ctx)).toEqual([
      { ...point, price_raw: 101 },
      { time: "2026-12-23", clock: "11:00", price_raw: 105 },
    ]);
  });

  it("日 K 上只上下移動不會丟掉時刻，左右移動才會", () => {
    const ctx = context(DAYS, "1d");
    const placed = toDisplay([point], ctx);
    expect(fromDisplay("text", [{ dataIndex: 1, value: 90 }], placed, [point], ctx)).toEqual([{ ...point, price_raw: 90 }]);
    expect(fromDisplay("text", [{ dataIndex: 2, value: 90 }], placed, [point], ctx)).toEqual([{ time: "2026-12-23", price_raw: 90 }]);
  });

  it.each(intervals)("手繪在 %s 來回不漂移，切到日 K 落在同一天", (interval) => {
    const ctx = context(keysOf(DAYS, interval), interval);
    const drawn = Array.from({ length: 40 }, (_, i) => ({ dataIndex: PER_DAY[interval] + (i * PER_DAY[interval]) / 41 - 0.45, value: 100 }));
    const saved = fromDisplay("brush", drawn, null, null, ctx);
    expect(saved.every((p) => p.time === "2026-12-22" && Math.abs(p.offset ?? 0) <= 0.5 && p.clock === undefined)).toBe(true);
    toDisplay(saved, ctx, "brush").forEach((p, i) => expect(p.dataIndex).toBeCloseTo((drawn[i] as { dataIndex: number }).dataIndex, 2));
    const daily = toDisplay(saved, context(DAYS, "1d"), "brush").map((p) => p.dataIndex);
    expect(Math.min(...daily)).toBeGreaterThanOrEqual(0.5);
    expect(Math.max(...daily)).toBeLessThanOrEqual(1.5);
    expect([...daily].sort((a, b) => a - b)).toEqual(daily);
  });

  it("不合法的時刻被擋下", () => {
    const item = { id: "x", tool: "horizontal_line", points: [{ ...point, clock: "25:00" }], created_mode: "raw", created_at: "" } as never;
    expect(itemProblem(item)).toContain("不合法");
  });

  it("面板：改日期保留時刻，摘要寫出時刻", () => {
    expect(editPoint("trend_line", [point, point], 0, { time: "2026-12-23" }, [], "stock")?.[0]).toEqual({ ...point, time: "2026-12-23" });
    expect(summary({ tool: "vertical_line", points: [point] } as never)).toBe("2026-12-22 10:45");
  });
});

it("除權息與進出場標記標在當日第一根", () => {
  const bars = keysOf(DAYS, "1h").map(bar);
  const event = { ex_date: "2026-12-21", prev_close: 100, ref_price: 95 };
  expect(placeEvents([event, { ...event, ex_date: "2026-12-23" }], bars).map((m) => m.index)).toEqual([0, 10]);
  const placed = placeMarkers([{ date: "2026-12-21", kind: "entry", priceRaw: 10 }], context(bars.map((b) => b.date), "1h"), bars);
  expect(placed[0]?.dataIndex).toBe(0);
});
