/** K 線進出場標記：定位換算、超出序列略過、與線條 overlay 互不清除。 */
import type { Chart, OverlayCreate, OverlayFilter } from "klinecharts";
import { describe, expect, it, vi } from "vitest";

import { createDrawingLayer } from "../../../src/chart/kline/drawing_layer";
import { createMarkerLayer } from "../../../src/chart/kline/marker_layer";
import { markerGaps, markerText, placeMarkers } from "../../../src/chart/model/markers";
import { buildBars } from "../../../src/chart/model/series";
import { createTimeline } from "../../../src/chart/model/timeline";
import type { DailyInterval, ChartMarker } from "../../../src/chart/port";
import { rawToForward } from "../../../src/data/adjust";
import { adjustSample, columnsOf } from "../chart/chart_support";

// 函式庫匯入時就讀 window；圖層只用到 registerOverlay
vi.mock("klinecharts", () => ({ registerOverlay: () => {}, registerFigure: () => {} }));
// 圖層只在 window 上聽鍵盤
vi.stubGlobal("window", new EventTarget());

const sample = adjustSample();
const meta = { adjust_events: sample.events, provisional_volume_date: null };

function context(adjust: "none" | "forward", interval: DailyInterval = "1d", bars = sample.bars) {
  const series = buildBars(columnsOf(bars), meta, adjust, interval);
  const timeline = createTimeline(
    series.map((b) => b.date),
    interval,
  );
  return { bars: series, ctx: { timeline, interval, adjust, events: sample.events, tickRule: "stock" as const } };
}

const dates = sample.bars.date;
const markers: ChartMarker[] = [
  { date: dates[0] as string, kind: "entry", priceRaw: 100 },
  { date: dates[3] as string, kind: "exit", priceRaw: 90 },
];

describe("placeMarkers", () => {
  it("原始價檢視：落在成交日那根、價格不變", () => {
    const { bars, ctx } = context("none");
    expect(placeMarkers(markers, ctx, bars).map((p) => [p.dataIndex, p.value])).toEqual([
      [0, 100],
      [3, 90],
    ]);
  });

  it("前復權檢視：成交價依事件換算", () => {
    const { bars, ctx } = context("forward");
    const placed = placeMarkers(markers, ctx, bars);
    expect(placed[0]?.value).toBeCloseTo(rawToForward(100, dates[0] as string, sample.events), 8);
    expect(placed[0]?.value).not.toBe(100);
  });

  it("買點畫在該根最低價、賣點畫在最高價，才不會和 K 棒疊在一起", () => {
    const { bars, ctx } = context("forward");
    expect(placeMarkers(markers, ctx, bars).map((p) => p.anchor)).toEqual([bars[0]?.low, bars[3]?.high]);
  });

  it("週 K 落在所屬的那一週", () => {
    const { bars, ctx } = context("none", "1w");
    const [, exit] = placeMarkers(markers, ctx, bars);
    const bar = bars[exit?.dataIndex ?? -1];
    expect(bar && bar.firstDate <= (dates[3] as string) && (dates[3] as string) <= bar.date).toBe(true);
  });

  it("超出目前序列的標記不畫（例如只載到近段歷史）", () => {
    const { bars, ctx } = context("none");
    const outside: ChartMarker[] = [
      { date: "1990-01-02", kind: "entry", priceRaw: 1 },
      { date: "2099-01-02", kind: "exit", priceRaw: 1 },
    ];
    expect(placeMarkers(outside, ctx, bars)).toEqual([]);
    expect(placeMarkers(markers, ctx, [])).toEqual([]);
  });
});

describe("標記的說明文字", () => {
  const exit: ChartMarker = { date: "2024-01-02", kind: "exit", priceRaw: 150, label: "賣 150.00｜+5.02%｜停損" };

  it("放得下才寫完整說明，再窄就一個字，最窄只留三角形", () => {
    expect(markerText(exit, Infinity)).toBe(exit.label);
    expect(markerText(exit, 60)).toBe("賣");
    expect(markerText(exit, 10)).toBe("");
    expect(markerText({ date: "2024-01-02", kind: "entry", priceRaw: 1 }, 60)).toBe("買");
  });

  it("距離只看同一側的鄰居", () => {
    const at = (kind: ChartMarker["kind"], dataIndex: number) => ({ marker: { ...exit, kind }, dataIndex, value: 1, anchor: 1 });
    expect(markerGaps([at("entry", 0), at("exit", 3), at("entry", 10), at("entry", 14)])).toEqual([10, Infinity, 4, 4]);
  });
});

/** 只實作兩個圖層用到的 overlay 操作。 */
function fakeChart() {
  let overlays: OverlayCreate[] = [];
  const matches = (o: OverlayCreate, f?: OverlayFilter) =>
    !f || Object.entries(f).every(([k, v]) => o[k as keyof OverlayCreate] === v);
  return {
    all: () => overlays,
    createOverlay: (o: OverlayCreate) => (overlays.push(o), o.id),
    removeOverlay: (f?: OverlayFilter) => ((overlays = overlays.filter((o) => !matches(o, f))), true),
    getOverlays: (f?: OverlayFilter) => overlays.filter((o) => matches(o, f)),
    overrideOverlay: () => true,
    convertToPixel: () => ({ x: 1, y: 2 }),
  };
}

describe("標記圖層", () => {
  const item = {
    id: "33333333-3333-4333-8333-333333333333",
    tool: "horizontal_line" as const,
    points: [{ time: dates[0] as string, price_raw: 100 }],
    created_mode: "raw" as const,
    created_at: "2026-12-21T20:30:00+08:00",
  };

  it("線條整批重畫不清掉標記；標記重畫也不清掉線條", () => {
    const chart = fakeChart();
    const { bars, ctx } = context("none");
    const drawings = createDrawingLayer(chart as unknown as Chart, new EventTarget() as HTMLElement, {
      data: () => null,
      scale: () => "linear",
      onChange: () => {},
      onSelect: () => {},
      onTool: () => {},
      onActivate: () => {},
      onContextMenu: () => {},
      onError: () => {},
    });
    const layer = createMarkerLayer(chart as unknown as Chart, { context: () => ctx, bars: () => bars, theme: () => "light" });
    drawings.setItems([item]);
    layer.set(markers);
    expect(chart.all()).toHaveLength(3);
    drawings.sync();
    layer.sync();
    expect(chart.all()).toHaveLength(3);
    layer.set([]);
    // 整組線條共用一個 overlay
    expect(chart.all().map((o) => o.id)).toEqual(["ks_drawings"]);
    expect(drawings.items()).toEqual([item]);
  });

  it("views() 回傳畫上去的標記與座標", () => {
    const chart = fakeChart();
    const { bars, ctx } = context("none");
    const layer = createMarkerLayer(chart as unknown as Chart, { context: () => ctx, bars: () => bars, theme: () => "dark" });
    layer.set(markers);
    expect(layer.views()).toEqual([
      { ...markers[0], barIndex: 0, displayPrice: 100, x: 1, y: 2 },
      { ...markers[1], barIndex: 3, displayPrice: 90, x: 1, y: 2 },
    ]);
  });
});
