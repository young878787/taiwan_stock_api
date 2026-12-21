import { describe, expect, it } from "vitest";
import { columnsToRows, concatColumns, daysToIso, emptyColumns, isoToDays } from "../../../src/data/columns";
import { decodeKbr } from "../../../src/data/kbr1";
import { contractBytes } from "./fixtures";

const nulls = () => decodeKbr(contractBytes("fixtures/kbr/nulls_3.kbr"));
const basic = () => decodeKbr(contractBytes("fixtures/kbr/basic_4.kbr"));

describe("日期換算", () => {
  it("ISO 日期與 1970 起日數互轉", () => {
    expect(isoToDays("1970-01-01")).toBe(0);
    expect(isoToDays("2016-02-29")).toBe(16860);
    expect(daysToIso(16860)).toBe("2016-02-29");
  });
});

describe("欄式資料", () => {
  it("hist + tail 依序串接", () => {
    const all = concatColumns(nulls(), basic());
    expect(all.n).toBe(7);
    expect(columnsToRows(all)).toEqual([...columnsToRows(nulls()), ...columnsToRows(basic())]);
  });

  it("空資料串接不影響內容", () => {
    expect(columnsToRows(concatColumns(emptyColumns(), basic()))).toEqual(columnsToRows(basic()));
  });

  it("日期重疊或倒序時拋錯，不靜默產生亂序序列", () => {
    expect(() => concatColumns(basic(), nulls())).toThrow(/日期/);
    expect(() => concatColumns(basic(), basic())).toThrow(/日期/);
  });

  it("圖表列：timestamp 為 UTC 當日零時、缺值為 null", () => {
    const [first] = columnsToRows(nulls());
    expect(first).toEqual({
      timestamp: Date.UTC(2008, 0, 2),
      date: "2008-01-02",
      open: null,
      high: 10.2,
      low: 9.9,
      close: 10,
      volume: null,
      turnover: null,
    });
  });
});
