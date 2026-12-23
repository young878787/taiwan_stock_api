import { spawnSync } from "node:child_process";
import { describe, expect, it } from "vitest";

import { csvName, toCsv } from "../../../src/ui/data_window/csv";
import { fieldsOf } from "../../../src/ui/data_window/fields";
import { dataUrlToBlob } from "../../../src/ui/shell/clipboard";
import { summaryOf } from "../../../src/ui/shell/use_chart_state";
import { row } from "./shell_support";

/** 以 Python 標準庫的 csv 讀回，和試算軟體的解讀一致。 */
function readBack(text: string): string[][] {
  const script = "import csv,io,json,sys; print(json.dumps(list(csv.reader(io.StringIO(sys.stdin.buffer.read().decode('utf-8-sig'), newline='')))))";
  const { stdout, stderr } = spawnSync("python3", ["-I", "-c", script], { input: Buffer.from(text, "utf-8"), encoding: "utf-8" });
  if (!stdout) throw new Error(stderr);
  return JSON.parse(stdout) as string[][];
}

const blank = row("2026-12-17", {
  bar: { ...row("2026-12-17").bar, volumeShares: NaN, turnoverTwd: NaN, close: 0.1 + 0.2 },
  indicators: [],
  chips: [],
  compare: [],
});

describe("匯出 CSV", () => {
  const rows = [row("2026-12-16"), blank];
  const text = toCsv(rows);

  it("UTF-8 BOM、CRLF", () => {
    expect([...Buffer.from(text, "utf-8").subarray(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(text.match(/\r\n/g)).toHaveLength(3);
    expect(text.replaceAll("\r\n", "")).not.toMatch(/[\r\n]/);
  });

  it("Python csv 讀回：列數與逐值相同，原值不四捨五入、量為股、缺值留空", () => {
    const [head, first, second] = readBack(text);
    expect(head).toEqual([
      "日期", "開", "高", "低", "收", "成交量(股)", "成交金額(元)",
      "SMA(20)", "KD(9,3,3) K", "KD(9,3,3) D", "均量(5,20) 短期均量(股)", "均量(5,20) 長期均量(股)",
      "三大法人 合計(股)", "三大法人 外資(股)", "三大法人 投信(股)", "三大法人 自營商(股)", "2317 收盤",
    ]);
    expect(first).toEqual([
      "2026-12-16", "1080", "1090", "1070.5", "1085", "31204567", "33812345678",
      "1012.123456789", "80.5", "", "1234.5", "2000000", "", "1500000", "-300000", "34000", "212.5",
    ]);
    expect(second?.slice(0, 8)).toEqual(["2026-12-17", "1080", "1090", "1070.5", "0.30000000000000004", "", "", ""]);
    expect(second).toHaveLength(head?.length ?? 0);
  });

  it("價格欄不是收盤時寫進欄名", () => {
    const high = row("2026-12-16", { indicators: [{ index: 0, id: "sma", params: { n: 5, source: "high" }, values: { value: 1 }, colors: {} }], chips: [], compare: [] });
    expect(readBack(toCsv([high]))[0]?.at(-1)).toBe("SMA(5,high)");
  });

  it("檔名：代碼、週期、復權、起訖；重播另外標明", () => {
    const of = { symbol: "2330", interval: "1d", adjust: "原始價", from: "2024-01-02", to: "2026-12-17", replay: false } as const;
    expect(csvName(of)).toBe("2330_1d_原始價_20240102_20261217.csv");
    expect(csvName({ ...of, replay: true })).toBe("2330_1d_原始價_20240102_20261217_重播.csv");
  });
});

describe("資料視窗", () => {
  const group = (title: string, info = row("2026-12-17"), adjust: "none" | "forward" = "none") =>
    Object.fromEntries(fieldsOf(info, adjust, "stock").find((g) => g.title.startsWith(title))?.fields.map(({ name, text }) => [name, text]) ?? []);

  it("行情：價格依升降單位、量為張、金額為億元、振幅以基準價計", () => {
    expect(group("行情")).toEqual({
      日期: "2026-12-17", 開: "1,080", 高: "1,090", 低: "1,070.5", 收: "1,085", 漲跌: "+10", 漲跌幅: "+0.93%", 振幅: "1.81%",
      "成交量（張）": "31,205", "成交金額（億元）": "338.12",
    });
    expect(group("行情", row("2026-12-17"), "forward")).toMatchObject({ 收: "1,085.00", 漲跌: "+10.00" });
  });

  it("週、月 K 顯示起迄；缺值與沒有基準時是「—」；零股不顯示成 0 張", () => {
    const base = row("2026-12-18");
    const info = { ...base, bar: { ...base.bar, firstDate: "2026-12-14", volumeShares: 320, turnoverTwd: NaN }, base: null, change: null, changePct: null };
    expect(group("行情", info)).toMatchObject({ 日期: "2026-12-14～2026-12-18", 漲跌: "—", 漲跌幅: "—", 振幅: "—", "成交量（張）": "0.320", "成交金額（億元）": "—" });
  });

  it("指標、籌碼、比較", () => {
    expect(group("指標")).toEqual({ "SMA 20": "1,012.12" });
    expect(group("KD")).toEqual({ K: "80.50", D: "—" });
    expect(group("均量")).toEqual({ 短期均量: "1", 長期均量: "2,000" });
    expect(group("三大法人（張）缺 2 日")).toEqual({ 合計: "—", 外資: "+1,500", 投信: "-300", 自營商: "+34" });
    expect(group("比較")).toEqual({ 2317: "-1.23%" });
    const margin = row("2026-12-17", { chips: [{ kind: "margin", values: { margin_balance: 25_480_000, short_balance: 312_000, short_ratio: 1.2245 }, missingDays: 0 }] });
    expect(group("融資融券", margin)).toEqual({ 融資餘額: "25,480", 融券餘額: "312", 券資比: "1.22%" });
  });
});

it("圖表的文字摘要", () => {
  const shown = { symbol: "2330", meta: { name: "台積電", tick_rule: "stock" } } as never;
  expect(summaryOf(shown, "1d", row("2026-12-17"), false)).toBe("2330 台積電 日 K，2026-12-17 收 1,085，漲 0.93%");
  expect(summaryOf(shown, "1w", row("2026-12-17", { changePct: -1.5 }), true)).toBe("2330 台積電 週 K，2026-12-17 收 1,085.00，跌 1.50%");
});

it("data URL 轉 Blob", async () => {
  const blob = dataUrlToBlob(`data:image/png;base64,${Buffer.from([137, 80, 0, 255]).toString("base64")}`);
  expect(blob.type).toBe("image/png");
  expect([...new Uint8Array(await blob.arrayBuffer())]).toEqual([137, 80, 0, 255]);
});
