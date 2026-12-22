import { describe, expect, it } from "vitest";

import type { Watchlist } from "../../../../src/data";
import { MAX_SYMBOLS } from "../../../../src/ui/state/defaults";
import { add, addSection, collapseSection, copyOf, groupsOf, moveSection, nudge, place, remove, removeSection, renameSection } from "../../../../src/ui/watchlist/edit";

const plain: Watchlist = { id: "l", name: "自選", symbols: ["1101", "2330", "2317"], updated_at: "2026-12-22T00:00:00Z" };
const grouped: Watchlist = {
  ...plain,
  symbols: ["0050", "2330", "2454", "2881", "2882"],
  sections: [
    { id: "a", name: "半導體", symbols: ["2330", "2454"] },
    { id: "b", name: "金融", collapsed: true, symbols: ["2881", "2882"] },
  ],
};
const shape = (list: Watchlist) => groupsOf(list).map((g) => [g.id, g.symbols.join(",")]);

describe("分組的解讀", () => {
  it("沒有 sections 的舊文件：全部是未分組", () => {
    expect(shape(plain)).toEqual([[null, "1101,2330,2317"]]);
  });

  it("舊前端只改 symbols：刪掉的不再出現、新增的是未分組、組內順序依 symbols", () => {
    const touched = { ...grouped, symbols: ["2454", "0050", "2330", "2882", "9999"] };
    expect(shape(touched)).toEqual([[null, "0050,9999"], ["a", "2454,2330"], ["b", "2882"]]);
  });

  it("同一代碼出現在多組時以第一組為準", () => {
    const twice = { ...grouped, sections: [...(grouped.sections ?? []), { id: "c", name: "重複", symbols: ["2330"] }] };
    expect(shape(twice).at(-1)).toEqual(["c", ""]);
  });
});

describe("編輯", () => {
  it("新增排在未分組的最後；已有或已滿不變", () => {
    expect(shape(add("2412")(grouped))[0]).toEqual([null, "0050,2412"]);
    expect(add("2330")(grouped)).toBe(grouped);
    const full = { ...plain, symbols: Array.from({ length: MAX_SYMBOLS }, (_, i) => String(1000 + i)) };
    expect(add("9999")(full)).toBe(full);
  });

  it("移動：同組換序、跨組、組尾；symbols 同步成畫面順序", () => {
    expect(place("2317", { section: null, before: "1101" })(plain).symbols).toEqual(["2317", "1101", "2330"]);
    expect(place("2317", { section: null, before: "1101" })(plain).sections).toBeUndefined();
    const moved = place("0050", { section: "b", before: "2882" })(grouped);
    expect(shape(moved)).toEqual([[null, ""], ["a", "2330,2454"], ["b", "2881,0050,2882"]]);
    expect(moved.symbols).toEqual(["2330", "2454", "2881", "0050", "2882"]);
    expect(shape(place("2330", { section: null, before: null })(grouped))[0]).toEqual([null, "0050,2330"]);
  });

  it("原地放下不產生改動；目標分組已被刪掉時退回未分組", () => {
    expect(place("2330", { section: "a", before: "2454" })(grouped)).toBe(grouped);
    expect(place("2330", { section: "a", before: "2330" })(grouped)).toBe(grouped);
    expect(shape(place("2330", { section: "gone", before: null })(grouped))[0]).toEqual([null, "0050,2330"]);
  });

  it("鍵盤換位：到邊緣跨組，頭尾不動", () => {
    expect(nudge("2317", -1)(plain).symbols).toEqual(["1101", "2317", "2330"]);
    expect(nudge("1101", 1)(plain).symbols).toEqual(["2330", "1101", "2317"]);
    expect(nudge("2317", 1)(plain)).toBe(plain);
    expect(shape(nudge("2454", 1)(grouped))).toEqual([[null, "0050"], ["a", "2330"], ["b", "2454,2881,2882"]]);
    expect(shape(nudge("2330", -1)(grouped))[0]).toEqual([null, "0050,2330"]);
  });

  it("分組新增、改名、收合、換順序；刪除分組保留成員", () => {
    const added = addSection("觀察", "c")(plain);
    expect(added.sections).toEqual([{ id: "c", name: "觀察", symbols: [] }]);
    expect(renameSection("a", "晶圓")(grouped).sections?.[0]?.name).toBe("晶圓");
    expect(collapseSection("b", false)(grouped).sections?.[1]).not.toHaveProperty("collapsed");
    expect(shape(moveSection("a", 1)(grouped)).map(([id]) => id)).toEqual([null, "b", "a"]);
    expect(moveSection("a", -1)(grouped)).toBe(grouped);
    const gone = removeSection("a")(grouped);
    expect(shape(gone)).toEqual([[null, "0050,2330,2454"], ["b", "2881,2882"]]);
    expect(removeSection("c")(added)).not.toHaveProperty("sections");
    expect(shape(remove("2330")(grouped))[1]).toEqual(["a", "2454"]);
  });

  it("複製清單：內容相同、所有 id 都是新的", () => {
    const copy = copyOf(grouped, "複本", () => "new");
    expect(copy.symbols).toEqual(grouped.symbols);
    expect(copy.id).not.toBe(grouped.id);
    expect(copy.sections?.map((s) => s.id)).toEqual(["new", "new"]);
  });
});
