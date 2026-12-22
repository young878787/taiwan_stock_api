/** 副圖：版面內容的修改，以及套到圖上的高度、收合、順序（以假的函式庫物件驗證；含籌碼副圖）。 */
import { describe, expect, it } from "vitest";

import type { ChartHost, PaneEntry } from "../../../src/chart/kline/host";
import { createPanes, paneScale } from "../../../src/chart/kline/viewport/panes";
import type { PaneSize } from "../../../src/chart/port";
import type { Layout } from "../../../src/data";
import { neighbours, removePane, resizePane, swapPanes, type SubKey } from "../../../src/ui/nav/pane_edit";

const indicator = (index: number): SubKey => ({ kind: "indicator", index });
const INSTITUTIONAL: SubKey = { kind: "chips", chips: "institutional" };
const MARGIN: SubKey = { kind: "chips", chips: "margin" };

const layout = {
  indicators: [
    { id: "sma", params: { n: 20 } },
    { id: "macd", params: {}, pane: { height: 120 } },
    { id: "rsi", params: { n: 14 } },
  ],
  chips: [
    { kind: "institutional", series: "total" },
    { kind: "margin", series: "margin_balance" },
  ],
} as unknown as Layout;

describe("版面的修改", () => {
  it("高度與收合合併進同一個 pane；籌碼以種類找", () => {
    expect(resizePane(layout, indicator(1), { collapsed: true })(layout).indicators[1]?.pane).toEqual({ height: 120, collapsed: true });
    expect(resizePane(layout, MARGIN, { height: 90 })(layout).chips?.[1]).toEqual({ kind: "margin", series: "margin_balance", pane: { height: 90 } });
  });
  it("別的分頁先改過順序：以內容找到同一個指標", () => {
    const moved = { ...layout, indicators: [...layout.indicators].reverse() };
    expect(resizePane(layout, indicator(1), { height: 200 })(moved).indicators.map((item) => item.pane?.height)).toEqual([undefined, 200, undefined]);
    expect(swapPanes(layout, indicator(1), indicator(2))(moved).indicators.map(({ id }) => id)).toEqual(["macd", "rsi", "sma"]);
  });
  it("對調整筆設定；指標與籌碼不能互換", () => {
    expect(swapPanes(layout, indicator(2), indicator(1))(layout).indicators).toEqual([layout.indicators[0], { ...layout.indicators[2], color_index: 2 }, { ...layout.indicators[1], color_index: 1 }]);
    expect(swapPanes(layout, MARGIN, INSTITUTIONAL)(layout).chips?.map(({ kind }) => kind)).toEqual(["margin", "institutional"]);
    expect(swapPanes(layout, indicator(2), INSTITUTIONAL)(layout)).toBe(layout);
  });
  it("移除", () => {
    expect(removePane(layout, indicator(1))(layout).indicators.map(({ id }) => id)).toEqual(["sma", "rsi"]);
    expect(removePane(layout, INSTITUTIONAL)(layout).chips?.map(({ kind }) => kind)).toEqual(["margin"]);
  });
  it("相鄰的副圖只在同一組裡找", () => {
    const panes = [indicator(1), indicator(2), INSTITUTIONAL, MARGIN].map((key, i) => ({ key, top: 300 + i * 100, height: 100 }));
    expect(neighbours(panes, indicator(1))).toEqual({ up: null, down: indicator(2) });
    expect(neighbours(panes, indicator(2))).toEqual({ up: indicator(1), down: null });
    expect(neighbours(panes, INSTITUTIONAL)).toEqual({ up: null, down: MARGIN });
  });
});

describe("paneScale", () => {
  it("合計不超過六成時照原尺寸", () => expect(paneScale([100, 100], 0, 500)).toBe(1));
  it("超過時等比縮小，收合的副圖先扣掉", () => {
    expect(paneScale([300, 300], 0, 500)).toBeCloseTo(0.5);
    expect(paneScale([300], 1, 500)).toBeCloseTo((300 - 28) / 300);
  });
});

interface Options {
  height: number;
  minHeight?: number;
  state?: string;
  order?: number;
}

/** 只有副圖會用到的那幾個函式庫方法。 */
function fakeHost(entries: PaneEntry[], height = 700) {
  const options = new Map<string, Options>(["candle_pane", ...entries.map(({ paneId }) => paneId)].map((id) => [id, { height: 100, order: 0 }]));
  let writes = 0;
  const chart = {
    getSize: () => ({ height }),
    getPaneOptions: (id: string) => options.get(id) ?? null,
    setPaneOptions: ({ id, ...next }: Options & { id: string }) => {
      writes++;
      options.set(id, { ...(options.get(id) as Options), ...next });
    },
  };
  const host = { view: () => ({ chart, container: null }), panes: () => entries } as unknown as ChartHost;
  return { host, options, writes: () => writes };
}

const entries: PaneEntry[] = [
  { key: indicator(1), paneId: "pane_macd#0" },
  { key: indicator(2), paneId: "pane_rsi#0" },
  { key: INSTITUTIONAL, paneId: "pane_chips" },
];
const sizes = (...list: [SubKey, PaneSize][]) => list.map(([key, size]) => ({ key, size }));

describe("createPanes", () => {
  it("還原高度、收合與順序；籌碼副圖同樣處理", () => {
    const { host, options } = fakeHost(entries);
    createPanes(host, () => {}).sync(sizes([indicator(1), { height: 150 }], [INSTITUTIONAL, { collapsed: true }]));
    expect(options.get("pane_macd#0")).toMatchObject({ height: 150, state: "normal", order: 1 });
    expect(options.get("pane_rsi#0")).toMatchObject({ height: 100, state: "normal", order: 2 });
    expect(options.get("pane_chips")).toMatchObject({ height: 28, minHeight: 28, state: "minimize", order: 3 });
  });

  it("總高超過六成時等比縮小；拖完換回原尺寸存檔，送回來時不再重排", () => {
    const { host, options, writes } = fakeHost(entries.slice(0, 2), 500);
    const panes = createPanes(host, () => {});
    panes.sync(sizes([indicator(1), { height: 300 }], [indicator(2), { height: 300 }]));
    expect([options.get("pane_macd#0")?.height, options.get("pane_rsi#0")?.height]).toEqual([150, 150]);
    // 拖兩個副圖之間的分隔線：一增一減
    (options.get("pane_macd#0") as Options).height = 180;
    (options.get("pane_rsi#0") as Options).height = 120;
    expect(panes.dragged()).toEqual([
      { key: indicator(1), height: 360 },
      { key: indicator(2), height: 240 },
    ]);
    const before = writes();
    panes.sync(sizes([indicator(1), { height: 360 }], [indicator(2), { height: 240 }]));
    expect(writes()).toBe(before);
    expect(panes.dragged()).toEqual([]);
  });

  it("拖出範圍的高度夾在 60～600", () => {
    const { host, options } = fakeHost(entries.slice(0, 1), 2000);
    const panes = createPanes(host, () => {});
    panes.sync([]);
    (options.get("pane_macd#0") as Options).height = 900;
    expect(panes.dragged()).toEqual([{ key: indicator(1), height: 600 }]);
    expect(options.get("pane_macd#0")?.height).toBe(600);
  });

  it("最大化再還原：原本收合的仍收合；副圖移除時一併離開最大化", () => {
    const { host, options } = fakeHost(entries);
    const panes = createPanes(host, () => {});
    panes.sync(sizes([INSTITUTIONAL, { collapsed: true }]));
    panes.setState(INSTITUTIONAL, "maximized");
    expect(options.get("pane_chips")?.state).toBe("maximize");
    expect(panes.maximized()).toEqual(INSTITUTIONAL);
    panes.setState(INSTITUTIONAL, "normal");
    expect(options.get("pane_chips")).toMatchObject({ state: "minimize", height: 28 });

    panes.setState(INSTITUTIONAL, "maximized");
    const left = fakeHost(entries.slice(0, 2));
    Object.assign(host, left.host);
    panes.sync([]);
    expect(panes.maximized()).toBeNull();
    expect(left.options.get("candle_pane")?.state).toBe("normal");
  });

  it("主圖也能最大化", () => {
    const { host, options } = fakeHost(entries);
    const panes = createPanes(host, () => {});
    panes.sync([]);
    panes.setState({ kind: "main" }, "maximized");
    expect(options.get("candle_pane")?.state).toBe("maximize");
    expect(panes.maximized()).toEqual({ kind: "main" });
  });
});
