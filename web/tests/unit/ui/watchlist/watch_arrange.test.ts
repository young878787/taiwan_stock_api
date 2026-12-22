import { describe, expect, it } from "vitest";

import type { Watchlist } from "../../../../src/data";
import { ICON_COLORS, iconColor } from "../../../../src/ui/common/icon_color";
import { arrange, dropAt, neighbour, nextSort, visibleQuote, type Box, type QuoteItem } from "../../../../src/ui/watchlist/arrange";
import { parsePrefs } from "../../../../src/ui/watchlist/prefs";

const quote = (symbol: string, change_pct: number | null, date = "2026-12-18"): QuoteItem => ({
  symbol, date, close: 100, base: 100, change: change_pct, change_pct, volume_shares: 1000, avg_volume_30d_shares: null, ex_dividend: false, provisional: false,
});
const quotes = new Map([quote("1", 1), quote("2", null), quote("3", -2), quote("4", 5), quote("5", 1, "2026-12-01")].map((q) => [q.symbol, q]));
const list: Watchlist = {
  id: "l", name: "自選", symbols: ["1", "2", "3", "4", "5"], updated_at: "",
  sections: [{ id: "a", name: "A", collapsed: true, symbols: ["3"] }, { id: "b", name: "B", symbols: ["4", "5"] }],
};
const order = (...args: Parameters<typeof arrange>) => arrange(...args).map((g) => g.symbols.join(""));

describe("排序", () => {
  it("三態：數字先大到小、代碼先小到大，第三次取消", () => {
    const first = nextSort(null, "change_pct");
    expect(first).toEqual({ key: "change_pct", descending: true });
    const second = nextSort(first, "change_pct");
    expect(second).toEqual({ key: "change_pct", descending: false });
    expect(nextSort(second, "change_pct")).toBeNull();
    expect(nextSort(second, "symbol")).toEqual({ key: "symbol", descending: false });
  });

  it("在分組內排，不改清單；缺值不論升降都在最後", () => {
    const flat = { ...list, sections: undefined };
    expect(order(flat, { key: "change_pct", descending: true }, quotes, null)).toEqual(["41532"]);
    expect(order(flat, { key: "change_pct", descending: false }, quotes, null)).toEqual(["31542"]);
    expect(order(list, { key: "symbol", descending: true }, quotes, null)).toEqual(["21", "3", "54"]);
    expect(list.symbols).toEqual(["1", "2", "3", "4", "5"]);
  });

  it("截止日之後的行情視同缺值，不影響排序", () => {
    expect(visibleQuote(quotes.get("4"), "2026-12-17")).toBeNull();
    expect(visibleQuote(quotes.get("4"), "2026-12-18")).not.toBeNull();
    expect(order({ ...list, sections: undefined }, { key: "change_pct", descending: true }, quotes, "2026-12-10")).toEqual(["51234"]);
  });
});

it("上一檔／下一檔：略過收合的分組、頭尾相接、不在清單時從頭或尾開始", () => {
  const groups = arrange(list, null, quotes, null);
  expect(neighbour(groups, "2", 1)).toBe("4");
  expect(neighbour(groups, "5", 1)).toBe("1");
  expect(neighbour(groups, "1", -1)).toBe("5");
  expect(neighbour(groups, "9", 1)).toBe("1");
  expect(neighbour(groups, "9", -1)).toBe("5");
  expect(neighbour([], "1", 1)).toBeNull();
});

describe("拖曳落點", () => {
  const boxes: Box[] = [
    { section: null, symbol: "1", top: 0, bottom: 40 },
    { section: null, symbol: "2", top: 40, bottom: 80 },
    { section: "a", symbol: null, top: 80, bottom: 100 },
    { section: "a", symbol: "3", top: 100, bottom: 140 },
  ];
  it.each([
    [5, { section: null, before: "1", line: 0 }],
    [30, { section: null, before: "2", line: 40 }],
    [75, { section: null, before: null, line: 80 }],
    [85, { section: null, before: null, line: 80 }],
    [95, { section: "a", before: "3", line: 100 }],
    [500, { section: "a", before: null, line: 140 }],
  ])("高度 %i", (y, expected) => expect(dropAt(boxes, y)).toEqual(expected));
  it("沒有任何列", () => expect(dropAt([], 10)).toBeNull());
});

describe("色塊圖示", () => {
  const luminance = (hex: string) => {
    const channel = (at: number) => {
      const v = parseInt(hex.slice(at, at + 2), 16) / 255;
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
  };
  it("白字對每個底色 ≥ 4.5:1", () => {
    for (const color of ICON_COLORS) expect(1.05 / (luminance(color) + 0.05), color).toBeGreaterThanOrEqual(4.5);
  });
  it("同一代碼同色，且分布到所有顏色", () => {
    expect(iconColor("2330")).toBe(iconColor("2330"));
    expect(new Set(Array.from({ length: 200 }, (_, i) => iconColor(String(2300 + i)))).size).toBe(ICON_COLORS.length);
  });
});

it("顯示設定：壞掉的內容回到預設值", () => {
  expect(parsePrefs(null, true)).toMatchObject({ volume: false, sort: null, detailOpen: true });
  expect(parsePrefs({ sort: { key: "bogus" }, detailHeight: "x", detailOpen: 1 }, false)).toMatchObject({ sort: null, detailOpen: false });
  expect(parsePrefs({ volume: true, sort: { key: "close", descending: true }, detailHeight: 5 }, true)).toMatchObject({
    volume: true, sort: { key: "close", descending: true }, detailHeight: 120,
  });
});
