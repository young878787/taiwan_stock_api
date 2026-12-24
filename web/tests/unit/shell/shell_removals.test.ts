/** 移除後的復原：回到原位、顏色不變、套回原本那一份；以及網址與狀態說明。 */
import { computed, signal } from "@preact/signals";
import { describe, expect, it } from "vitest";

import type { Layout, Watchlist } from "../../../src/data";
import { reasonText } from "../../../src/ui/format/labels";
import { chartHash, parseRoute } from "../../../src/ui/services";
import { createRemovals } from "../../../src/ui/state/removals";

function collection<T extends { id: string; name: string; updated_at: string }>(...docs: T[]) {
  const items = signal(docs);
  const selectedId = signal<string | null>(docs[0]?.id ?? null);
  const current = computed(() => items.value.find((d) => d.id === selectedId.value) ?? null);
  return {
    items,
    selectedId,
    current,
    select: (id: string | null) => void (selectedId.value = id),
    update(edit: (doc: T) => T) {
      const doc = current.peek();
      if (doc) items.value = items.value.map((d) => (d === doc ? edit(doc) : d));
    },
  };
}

const layout = (id: string) =>
  ({
    id,
    name: id,
    updated_at: "",
    indicators: [
      { id: "sma", params: { n: 5 } },
      { id: "sma", params: { n: 20 }, style: { color: "#123456" } },
      { id: "macd", params: {}, pane: { height: 120 } },
    ],
    chips: [
      { kind: "institutional", series: "foreign" },
      { kind: "margin", series: "margin_balance" },
    ],
  }) as unknown as Layout;
const list = (id: string): Watchlist => ({
  id,
  name: id,
  updated_at: "",
  symbols: ["2330", "2317", "2303", "0050"],
  sections: [{ id: "s", name: "半導體", symbols: ["2317", "2303"] }],
});

function setup() {
  const layouts = collection(layout("A"), layout("B"));
  const watchlists = collection(list("甲"), list("乙"));
  const notices: { text: string; undo: (() => void) | undefined }[] = [];
  const removals = createRemovals({ layouts, watchlists, notify: (text, _alert, undo) => void notices.push({ text, undo }) });
  return { layouts, watchlists, notices, removals, undo: () => notices.at(-1)?.undo?.() };
}

describe("移除後復原", () => {
  it("自選：回到原本的分組與位置", () => {
    const t = setup();
    t.removals.symbol("2317");
    expect(t.watchlists.current.value?.symbols).not.toContain("2317");
    expect(t.notices[0]?.text).toBe("已從「甲」移除 2317");
    t.undo();
    expect(t.watchlists.current.value?.sections?.[0]?.symbols).toEqual(["2317", "2303"]);
    expect(t.watchlists.current.value?.symbols).toHaveLength(4);
  });

  it("指標：位置、參數、樣式與副圖高度都回來，其他線不換色", () => {
    const t = setup();
    const before = t.layouts.current.value as Layout;
    const item = before.indicators[1] as Layout["indicators"][number];
    t.removals.indicator(item, 1, "SMA 20");
    expect(t.layouts.current.value?.indicators.map(({ id }) => id)).toEqual(["sma", "macd"]);
    t.undo();
    const after = t.layouts.current.value?.indicators ?? [];
    expect(after[1]).toEqual(item);
    expect(after.map((entry, i) => entry.color_index ?? i)).toEqual([0, 1, 2]);
    expect(after[2]).toMatchObject({ id: "macd", pane: { height: 120 } });
  });

  it("籌碼副圖連同序列回到原位；期間又加回來就不重複", () => {
    const t = setup();
    const chips = t.layouts.current.value?.chips;
    t.removals.chips("institutional", "三大法人");
    expect(t.layouts.current.value?.chips?.map(({ kind }) => kind)).toEqual(["margin"]);
    t.undo();
    expect(t.layouts.current.value?.chips).toEqual(chips);
    t.undo();
    expect(t.layouts.current.value?.chips).toEqual(chips);
  });

  it("套用樣版可以退回原本的指標", () => {
    const t = setup();
    const before = t.layouts.current.value?.indicators;
    t.removals.template("均線組", []);
    expect(t.layouts.current.value?.indicators).toEqual([]);
    t.undo();
    expect(t.layouts.current.value?.indicators).toEqual(before);
  });

  it("換過版面後復原：切回原本那一份，不動另一份；那一份已刪除時說明原因", () => {
    const t = setup();
    t.removals.template("均線組", []);
    t.layouts.select("B");
    t.undo();
    expect(t.layouts.current.value?.id).toBe("A");
    expect(t.layouts.items.value.map(({ indicators }) => indicators.length)).toEqual([3, 3]);
    t.removals.template("均線組", []);
    t.layouts.select("B");
    t.layouts.items.value = t.layouts.items.value.filter(({ id }) => id === "B");
    t.undo();
    expect(t.notices.at(-1)?.text).toBe("原本那一份已刪除，無法復原");
    expect(t.layouts.current.value?.indicators).toHaveLength(3);
  });

  it("沒有東西可移除時不通知", () => {
    const t = setup();
    t.removals.symbol("9999");
    expect(t.notices).toEqual([]);
  });
});

describe("網址與狀態說明", () => {
  it("看盤頁網址帶標的；不合格式的忽略", () => {
    expect(parseRoute(chartHash("00981A"))).toEqual({ page: "chart", runId: "", symbol: "00981A" });
    expect(parseRoute("#/?symbol=00981a").symbol).toBe("00981A");
    expect(parseRoute("#/?symbol=<script>").symbol).toBe("");
    expect(parseRoute("#/system?run=r-1&symbol=2330")).toEqual({ page: "system", runId: "r-1", symbol: "" });
  });
  it("燈號原因用白話；沒有對應的照後端說明", () => {
    expect(reasonText({ rule: "heartbeat_stale", detail: "collector 心跳已 354 秒未更新" })).not.toContain("collector");
    expect(reasonText({ rule: "freshness_lag", detail: "daily 資料至 2026-12-18，落後 1 個交易日" })).toBe("日K 資料至 2026-12-18，落後 1 個交易日");
    expect(reasonText({ rule: "disk_low", detail: "資料磁碟剩 1.0 GB" })).toBe("資料磁碟剩 1.0 GB");
  });
});
