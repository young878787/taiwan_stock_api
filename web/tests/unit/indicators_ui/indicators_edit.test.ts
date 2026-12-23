import { describe, expect, it } from "vitest";

import type { Layout } from "../../../src/data";
import { addEntry, moveIndicator, type Item } from "../../../src/ui/indicators/edit";
import { ENTRIES } from "../../../src/ui/indicators/search";
import { newLayout } from "../../../src/ui/state/defaults";
import { MAX_INDICATORS, replaceIndicator } from "../../../src/ui/state/layout_edit";

const entry = (id: string) => {
  const found = ENTRIES.find((e) => e.id === id);
  if (!found) throw new Error(id);
  return found;
};
const layout = (...days: number[]): Layout => ({ ...newLayout(), indicators: days.map((n) => ({ id: "sma", params: { n, source: "close" } })) });
const days = (doc: Layout) => doc.indicators.map(({ params }) => params.n);

describe("加入", () => {
  it("指標帶預設參數加在最後，滿 20 個不再加", () => {
    expect(addEntry(entry("dmi"))(layout(5)).indicators.at(-1)).toEqual({ id: "dmi", params: { n: 14, adx_smooth: 14 } });
    const full = layout(...Array.from({ length: MAX_INDICATORS }, (_, i) => i + 1));
    expect(addEntry(entry("rsi"))(full)).toBe(full);
  });

  it("籌碼寫進 chips，每種最多一個；隱藏的改為顯示", () => {
    const one = addEntry(entry("institutional"))(layout(5));
    expect(one.chips).toEqual([{ kind: "institutional", series: "total" }]);
    expect(one.indicators).toHaveLength(1);
    expect(addEntry(entry("institutional"))(one)).toBe(one);
    expect(addEntry(entry("margin"))(one).chips).toEqual([
      { kind: "institutional", series: "total" },
      { kind: "margin", series: "margin_balance" },
    ]);
    const hidden = { ...one, chips: [{ kind: "institutional" as const, series: "foreign" as const, visible: false }] };
    expect(addEntry(entry("institutional"))(hidden).chips).toEqual([{ kind: "institutional", series: "foreign", visible: true }]);
  });
});

describe("換順序", () => {
  const doc = layout(5, 10, 20);
  const move = (from: number, to: number) => moveIndicator(doc.indicators[from] as Item, from, to)(doc);

  it("往前、往後移", () => {
    expect(days(move(2, 0))).toEqual([20, 5, 10]);
    expect(days(move(0, 2))).toEqual([10, 20, 5]);
  });

  it("超出範圍或該位置已經換人就不動", () => {
    expect(move(0, -1)).toBe(doc);
    expect(move(2, 3)).toBe(doc);
    expect(moveIndicator({ id: "sma", params: { n: 60, source: "close" } }, 0, 1)(doc)).toBe(doc);
  });
});

it("兩個一模一樣的指標：依位置改到正確的那一個", () => {
  const doc = layout(20, 5, 20);
  const target = doc.indicators[2] as Item;
  expect(days(replaceIndicator(target, { ...target, params: { n: 60, source: "close" } }, 2)(doc))).toEqual([20, 5, 60]);
  expect(days(replaceIndicator(target, null, 2)(doc))).toEqual([20, 5]);
  // 別的分頁移除了前面一個：位置對不上時以內容找
  expect(days(replaceIndicator(target, null, 2)(layout(20, 5)))).toEqual([5]);
});

it("移除、換序、新增都不改變其他指標的預設線色；新的挑沒人用的", () => {
  const colors = (doc: Layout) => Object.fromEntries(doc.indicators.map((item, i) => [String(item.params.n), item.color_index ?? i]));
  const doc = layout(5, 10, 20, 60);
  const removed = replaceIndicator(doc.indicators[0] as Item, null, 0)(doc);
  expect(colors(removed)).toEqual({ 10: 1, 20: 2, 60: 3 });
  expect(colors(moveIndicator(removed.indicators[2] as Item, 2, 0)(removed))).toEqual({ 10: 1, 20: 2, 60: 3 });
  const added = addEntry(entry("sma"))(replaceIndicator(removed.indicators[1] as Item, null, 1)(removed));
  expect(added.indicators.map(({ color_index }, i) => color_index ?? i)).toEqual([1, 3, 2]);
});
