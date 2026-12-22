import { describe, expect, it } from "vitest";

import { createItem, fromDisplay, patchItem, pointCount, toDisplay, uuid, type AnchorContext } from "../../../src/chart/model/drawing/drawings";
import { createTimeline } from "../../../src/chart/model/timeline";
import { adjustSample } from "./chart_support";

const s = adjustSample();

function context(overrides: Partial<AnchorContext> = {}): AnchorContext {
  return {
    timeline: createTimeline(s.bars.date, "1d"),
    interval: "1d",
    adjust: "forward",
    events: s.events,
    tickRule: "stock",
    ...overrides,
  };
}

describe("錨點換算（原始價＋交易日 ↔ 畫面）", () => {
  it("前復權顯示價等於樣本 anchors_forward（含停牌日與未來日期）", () => {
    const anchors = s.expected.anchors_forward;
    const display = toDisplay(
      anchors.map((a) => ({ time: a.time, price_raw: a.price_raw })),
      context(),
    );
    anchors.forEach((a, i) => {
      expect(display[i]?.value).toBeCloseTo(a.display_price, 9);
    });
    expect(display.map((p) => p.dataIndex)).toEqual([0, 5, 9, 21]);
  });

  it("原始價檢視：顯示價＝原始價", () => {
    const display = toDisplay([{ time: "2026-06-01", price_raw: 101 }], context({ adjust: "none" }));
    expect(display[0]).toEqual({ dataIndex: 0, value: 101 });
  });

  it("沒移動的點原封不動（含停牌日錨點）", () => {
    const original = [
      { time: "2026-06-09", price_raw: 100 },
      { time: "2026-06-12", price_raw: 92.123456 },
    ];
    const ctx = context();
    const baseline = toDisplay(original, ctx);
    const moved = [...baseline.slice(0, 1), { dataIndex: 7, value: 91 }];
    const points = fromDisplay("trend_line", moved, baseline, original, ctx);
    expect(points[0]).toEqual(original[0]);
    expect(points[1]).toEqual({ time: "2026-06-11", price_raw: 91 });
  });

  it("只有上下移動（日 K）：保留原日期，價格依該日因子換回原始價", () => {
    const original = [{ time: "2026-06-09", price_raw: 100 }];
    const ctx = context();
    const baseline = toDisplay(original, ctx);
    const points = fromDisplay("horizontal_line", baseline.map((p) => ({ ...p, value: 90 })), baseline, original, ctx);
    expect(points[0]?.time).toBe("2026-06-09");
    expect(points[0]?.price_raw).toBeCloseTo(90 / 0.9091, 4);
  });

  it("週 K 拖動後日期＝該桶的日期", () => {
    const weeks = createTimeline(["2026-06-05", "2026-06-12", "2026-06-15"], "1w");
    const ctx = context({ timeline: weeks, interval: "1w", adjust: "none" });
    const original = [{ time: "2026-06-02", price_raw: 101 }];
    const baseline = toDisplay(original, ctx);
    const points = fromDisplay("horizontal_line", baseline.map((p) => ({ ...p, value: 105 })), baseline, original, ctx);
    expect(points[0]).toEqual({ time: "2026-06-05", price_raw: 105 });
  });

  it("新畫的線：全部依畫面位置換算；價格不得 ≤ 0", () => {
    const ctx = context({ adjust: "none" });
    const points = fromDisplay("trend_line", [{ dataIndex: 1, value: 101.123456 }, { dataIndex: 11, value: -3 }], null, null, ctx);
    expect(points).toEqual([
      { time: "2026-06-02", price_raw: 101.1235 },
      { time: "2026-06-17", price_raw: 0.01 },
    ]);
  });

  it("部位工具的價格吸附升降單位（原始價上吸附）", () => {
    const ctx = context({ adjust: "none" });
    const placed = [
      { dataIndex: 0, value: 101.23 },
      { dataIndex: 5, value: 110.27 },
      { dataIndex: 5, value: 95.04 },
    ];
    const points = fromDisplay("long_position", placed, null, null, ctx);
    expect(points.map((p) => p.price_raw)).toEqual([101, 110.5, 95]);
  });
});

describe("線條物件", () => {
  const now = () => "2026-12-22T01:00:00.000Z";
  const points = [{ time: "2026-06-01", price_raw: 101 }];

  it("依契約欄位建立，工具專屬參數放 params", () => {
    const fib = createItem("fib_retracement", [...points, ...points], {}, "forward", now);
    expect(fib.created_mode).toBe("forward");
    expect(fib.params?.levels?.[0]).toBe(0);
    const position = createItem("short_position", [...points, ...points, ...points], { qtyLots: 3 }, "none", now);
    expect(position.params).toEqual({ qty_lots: 3 });
    expect(position.created_mode).toBe("raw");
    const text = createItem("text", points, {}, "none", now);
    expect(text.text).toBe("文字");
    expect(createItem("trend_line", points, { text: "忽略" }, "none", now)).not.toHaveProperty("text");
  });

  it("修改只動指定欄位並更新時間", () => {
    const item = createItem("long_position", [...points, ...points, ...points], {}, "none", now);
    const later = () => "2026-12-23T01:00:00.000Z";
    const next = patchItem(item, { qtyLots: 2, locked: true }, later);
    expect(next.params).toEqual({ qty_lots: 2 });
    expect(next.locked).toBe(true);
    expect(next.updated_at).toBe(later());
    expect(next.points).toEqual(item.points);
  });

  it("各工具的錨點數", () => {
    expect(pointCount("horizontal_line")).toBe(1);
    expect(pointCount("trend_line")).toBe(2);
    expect(pointCount("parallel_channel")).toBe(3);
    expect(pointCount("long_position")).toBe(3);
  });

  it("id 為 UUID v4", () => {
    const pattern = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
    expect(uuid()).toMatch(pattern);
    // 區網 http（非安全內容）沒有 crypto.randomUUID
    expect(uuid({ getRandomValues: (a) => crypto.getRandomValues(a) })).toMatch(pattern);
  });
});
