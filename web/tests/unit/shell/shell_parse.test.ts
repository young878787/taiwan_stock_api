import { describe, expect, it } from "vitest";

import { findEntries, type Command, type Entry, type PaletteMode } from "../../../src/ui/command/parse";
import { BUILTIN_TEMPLATES } from "../../../src/ui/indicators/templates";
import { symbol } from "./shell_support";

const symbols = [symbol("2330", "台積電"), symbol("2317", "鴻海"), symbol("1101", "台泥"), symbol("5309", "系統電")];
const command = (id: string, name: string, keywords?: string): Command => ({ id, name, ...(keywords && { keywords }), run: () => {} });
const commands = [
  command("adjust", "顯示原始價", "還原權值"),
  command("reset", "重設圖表"),
  command("template", "套用「均線組」"),
  command("csv", "下載 CSV（全部）", "匯出 excel"),
  command("system", "系統頁"),
  ...Array.from({ length: 12 }, (_, i) => command(`many${i}`, `很多 ${i}`)),
];
const label = (entry: Entry) => (entry.kind === "symbol" ? entry.item.symbol : entry.kind === "interval" ? entry.value : entry.command.id);
const find = (text: string, mode: PaletteMode = "all") =>
  findEntries(text, mode, { symbols, recent: [symbols[1], symbols[0]] as never, commands, common: ["reset", "沒有這個", "csv"] });
const first = (text: string, mode?: PaletteMode) => find(text, mode).flatMap(({ entries }) => entries.map(label))[0];

describe("指令面板的比對", () => {
  it("第一項：代碼、名稱、週期、指令", () => {
    expect(["2330", "台積", "臺積", "1w", "重設", "２３３０", "excel", "均線組"].map((text) => first(text))).toEqual([
      "2330", "2330", "2330", "1w", "reset", "2330", "csv", "template",
    ]);
  });

  it("週期只認完全相符，不分大小寫；1 是代碼開頭", () => {
    for (const [value, words] of [["1d", "d 1D 日"], ["1w", "W 1w 週 周"], ["1mo", "m 1m 1MO 月"]] as const) {
      for (const word of words.split(" ")) expect(first(word)).toBe(value);
    }
    expect(first("1")).toBe("1101");
    expect(find("週線").map(({ title }) => title)).not.toContain("週期");
  });

  it("標的排在指令前面，各自分組", () => {
    expect(find("系統").map(({ title, entries }) => [title, entries.map(label)])).toEqual([["標的", ["5309"]], ["指令", ["system"]]]);
  });

  it("指令：名稱開頭＞名稱包含＞關鍵字", () => {
    expect(find("原").flatMap(({ entries }) => entries.map(label))).toEqual(["adjust"]);
    expect(find("很多")[0]?.entries).toHaveLength(8);
  });

  it("沒有輸入時列最近看過的與常用指令；查無結果時是空的", () => {
    expect(find("  ").map(({ title, entries }) => [title, entries.map(label)])).toEqual([["最近看過", ["2317", "2330"]], ["指令", ["reset", "csv"]]]);
    expect(find("不存在的東西")).toEqual([]);
  });

  it("逗號開啟時只有週期", () => {
    expect(find("", "interval").flatMap(({ entries }) => entries.map(label))).toEqual(["15m", "1h", "4h", "1d", "1w", "1mo"]);
    expect(find("1", "interval")[0]?.entries.map(label)).toEqual(["15m", "1h", "1d", "1w", "1mo"]);
    for (const [text, value] of [["15", "15m"], ["1h", "1h"], ["60", "1h"], ["4H", "4h"]] as const) expect(first(text, "interval")).toBe(value);
    expect(first("週", "interval")).toBe("1w");
    expect(find("2330", "interval")).toEqual([]);
  });
});

it("內建樣版：均線組是六條均線＋均量，參數補齊", () => {
  const [ma] = BUILTIN_TEMPLATES;
  expect(ma?.name).toBe("均線組");
  expect(ma?.indicators.map(({ params }) => params.n)).toEqual([5, 10, 20, 60, 120, 240, undefined]);
  expect(ma?.indicators[0]).toEqual({ id: "sma", params: { n: 5, source: "close" } });
});
