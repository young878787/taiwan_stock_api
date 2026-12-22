import { describe, expect, it } from "vitest";

import { catalog } from "../../../src/indicators";
import { CATEGORIES, ENTRIES, searchEntries } from "../../../src/ui/indicators/search";

const ids = (query: string) => searchEntries(query).map(({ id }) => id);

describe("搜尋指標", () => {
  it.each([
    ["布林", "boll"],
    ["boll", "boll"],
    ["BOLL", "boll"],
    ["ｂｏｌｌ", "boll"],
    [" 布林 通道 ", "boll"],
    ["KDJ", "kd"],
    ["乖離", "bias"],
    ["%R", "wr"],
    ["adx", "dmi"],
    ["能量潮", "obv"],
    ["外資", "institutional"],
    ["券資比", "margin"],
  ])("%s 的第一筆是 %s", (query, id) => {
    expect(ids(query)[0]).toBe(id);
  });

  it("均線找得到 SMA、EMA 與成交量均線", () => {
    expect(ids("均線")).toEqual(expect.arrayContaining(["sma", "ema", "vol_ma"]));
  });

  it("代號完全相同排在只是包含的前面", () => {
    expect(ids("di")[0]).toBe("dmi");
    expect(ids("kd")[0]).toBe("kd");
  });

  it("查無結果是空的，不比對說明文字", () => {
    expect(ids("沒有這種指標")).toEqual([]);
    expect(ids("常用來設停損")).toEqual([]);
  });
});

describe("項目", () => {
  it("目錄的每個指標加上兩種籌碼，代號不重複且都有分類", () => {
    expect(ENTRIES.map(({ id }) => id)).toEqual([...catalog.indicators.map(({ id }) => id), "institutional", "margin"]);
    expect(new Set(ENTRIES.map(({ id }) => id)).size).toBe(ENTRIES.length);
    const known = CATEGORIES.map(([id]) => id);
    for (const { category, summary } of ENTRIES) {
      expect(known).toContain(category);
      expect(summary).not.toBe("");
    }
  });
});
