import { describe, expect, it } from "vitest";

import type { SymbolListResponse } from "../../../src/data/types/market";
import { searchSymbols } from "../../../src/ui/state/symbol_search";

type Item = SymbolListResponse["symbols"][number];
const item = (symbol: string, name: string, status: Item["status"] = "active"): Item => ({
  symbol,
  name,
  market: "TSE",
  category: "stock",
  industry: null,
  list_date: null,
  delist_date: null,
  status,
});

const LIST = [
  item("0050", "元大台灣50"),
  item("2330", "台積電"),
  item("2303", "聯電"),
  item("3443", "創意"),
  item("2841", "台開", "delisted"),
  item("00679B", "元大美債20年"),
  item("1101", "台泥"),
];
const codes = (query: string, limit?: number) => searchSymbols(LIST, query, limit).map((s) => s.symbol);

describe("標的搜尋", () => {
  it("代碼完全相符排最前，其次代碼前綴", () => {
    expect(codes("2330")).toEqual(["2330"]);
    expect(codes("23")).toEqual(["2303", "2330"]);
    expect(codes("00679b")).toEqual(["00679B"]);
  });

  it("中文名稱前綴；已下市排在上市中之後", () => {
    expect(codes("台")).toEqual(["1101", "2330", "2841", "0050"]);
    expect(codes("台積")).toEqual(["2330"]);
  });

  it("臺與台視為同字、全形數字視為半形", () => {
    expect(codes("臺積")).toEqual(["2330"]);
    expect(codes("２３３０")).toEqual(["2330"]);
  });

  it("名稱中段也找得到，但排在前綴之後；空字串沒有結果；遵守筆數上限", () => {
    expect(codes("美債")).toEqual(["00679B"]);
    expect(codes("  ")).toEqual([]);
    expect(codes("台", 2)).toEqual(["1101", "2330"]);
  });
});
