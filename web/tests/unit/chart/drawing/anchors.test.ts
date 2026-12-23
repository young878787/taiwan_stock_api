/** 正本換算：手繪的非整根位置、部位的進場日基準、複製與未移動的點。 */
import { describe, expect, it } from "vitest";

import type { DrawingPoint } from "../../../../src/data";
import type { ChartInterval } from "../../../../src/chart/port";
import { createItem, fromDisplay, itemProblem, patchItem, toDisplay, type AnchorContext } from "../../../../src/chart/model/drawing/drawings";
import { TOOLS } from "../../../../src/chart/model/drawing/tools";
import { createTimeline } from "../../../../src/chart/model/timeline";
import { adjustSample } from "../chart_support";
import { weekdays } from "./drawing_support";

const dates = weekdays(60);
const daily = createTimeline(dates, "1d");
/** 每個桶以最後一個交易日為日期。 */
const bucketed = (interval: ChartInterval) => {
  const key = (date: string) => {
    if (interval === "1mo") return date.slice(0, 7);
    return String(Math.floor((Date.parse(`${date}T00:00:00Z`) / 86_400_000 + 3) / 7));
  };
  return createTimeline(dates.filter((date, i) => i === dates.length - 1 || key(date) !== key(dates[i + 1] as string)), interval);
};
const context = (interval: ChartInterval): AnchorContext => ({
  timeline: interval === "1d" ? daily : bucketed(interval),
  daily,
  interval,
  adjust: "none",
  events: [],
  tickRule: "stock",
});

describe("手繪的非整根位置", () => {
  const drawn = [10, 10.4, 11.25, 13.5, 17.875].map((dataIndex) => ({ dataIndex, value: 100 }));
  const stored = fromDisplay("brush", drawn, null, null, context("1d"));

  it("日 K：存 offset，還原到同一處", () => {
    expect(stored[0]).toEqual({ time: dates[10], price_raw: 100 });
    expect(stored[1]).toEqual({ time: dates[10], offset: 0.4, price_raw: 100 });
    for (const point of stored) expect(Math.abs(point.offset ?? 0)).toBeLessThanOrEqual(0.5);
    toDisplay(stored, context("1d"), "brush").forEach((p, i) => expect(p.dataIndex).toBeCloseTo(drawn[i]?.dataIndex ?? NaN, 3));
  });

  it.each(["1w", "1mo"] as const)("切到 %s：保持先後不重疊，沒動過的點存回原物件", (interval) => {
    const ctx = context(interval);
    const placed = toDisplay(stored, ctx, "brush");
    placed.slice(1).forEach((p, i) => expect(p.dataIndex).toBeGreaterThan(placed[i]?.dataIndex ?? NaN));
    fromDisplay("brush", placed, placed, stored, ctx).forEach((p, i) => expect(p).toBe(stored[i]));
  });

  it.each(["1w", "1mo"] as const)("在 %s 圖畫的手繪，切回日 K 再切回來位置不變", (interval) => {
    const ctx = context(interval);
    const there = [0.6, 1.2, 1.45, 2.1].map((dataIndex) => ({ dataIndex, value: 100 }));
    const points = fromDisplay("highlighter", there, null, null, ctx);
    toDisplay(points, ctx, "highlighter").forEach((p, i) => expect(p.dataIndex).toBeCloseTo(there[i]?.dataIndex ?? NaN, 2));
    const days = toDisplay(points, context("1d"), "highlighter");
    days.slice(1).forEach((p, i) => expect(p.dataIndex).toBeGreaterThan(days[i]?.dataIndex ?? NaN));
  });
});

describe("部位的價格基準", () => {
  const sample = adjustSample();
  const ctx: AnchorContext = {
    timeline: createTimeline(sample.bars.date, "1d"),
    interval: "1d",
    adjust: "forward",
    events: sample.events,
    tickRule: "stock",
  };
  // 進場在除息、除權之前，右緣在之後：三個價格都用進場日的因子
  const points: DrawingPoint[] = [
    { time: "2026-06-02", price_raw: 102 },
    { time: "2026-06-12", price_raw: 110 },
    { time: "2026-06-12", price_raw: 98 },
  ];
  const factor = 0.8824921951219512;

  it("前復權時三個價格等比例縮放，風報比不變", () => {
    const values = toDisplay(points, ctx, "long_position").map((p) => p.value);
    [102, 110, 98].forEach((raw, i) => expect(values[i]).toBeCloseTo(raw * factor, 9));
  });

  it("前復權下拖停利：存進場日基準的合法檔位，其餘兩點原封不動", () => {
    const placed = toDisplay(points, ctx, "long_position");
    const next = fromDisplay("long_position", [placed[0], { ...placed[1], value: 105.13 * factor }, placed[2]] as typeof placed, placed, points, ctx);
    expect(next[0]).toBe(points[0]);
    expect(next[1]).toEqual({ time: "2026-06-12", price_raw: 105 });
    expect(next[2]).toBe(points[2]);
  });
});

describe("工具表與選項", () => {
  it.each(Object.entries(TOOLS))("%s：建立後合法，錨點數不對則否", (name, spec) => {
    const tool = name as keyof typeof TOOLS;
    const points = Array.from({ length: spec.points ?? 5 }, (_, i) => ({ time: dates[i] as string, price_raw: 100 + i }));
    expect(itemProblem(createItem(tool, points, {}, "none"))).toBeNull();
    expect(itemProblem(createItem(tool, [], {}, "none"))).not.toBeNull();
  });

  it("延伸與中線只帶給用得到的工具，修改時保留其他參數", () => {
    const at = (n: number) => Array.from({ length: n }, (_, i) => ({ time: dates[i] as string, price_raw: 100 }));
    const options = { extendLeft: true, middleLine: false, qtyLots: 3 };
    expect(createItem("rectangle", at(2), options, "none").params).toBeUndefined();
    const channel = createItem("parallel_channel", at(3), options, "none");
    expect(channel.params).toEqual({ extend_left: true, middle_line: false });
    expect(patchItem(channel, { extendRight: true, extendLeft: false }).params).toEqual({ extend_left: false, extend_right: true, middle_line: false });
  });
});
