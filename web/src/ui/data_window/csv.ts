/** 匯出 CSV（無 DOM 依賴）：原值輸出，不加千分位、不四捨五入；量一律為股；缺值留空。 */
import type { ChartInterval, CrosshairInfo } from "../../chart";
import { clockOf, timeText } from "../../chart/model/intraday";
import { catalog } from "../../indicators/catalog";
import { CHIPS_NAMES } from "../format/labels";
import { CHIPS_FIELDS } from "./fields";

interface Column {
  name: string;
  value: (row: CrosshairInfo) => string | number | null | undefined;
}

/** 有 BOM，Excel 直接開才不會亂碼。 */
const BOM = "\uFEFF";

const BAR_COLUMNS: readonly Column[] = [
  { name: "日期", value: ({ bar }) => timeText(bar.date) },
  { name: "開", value: ({ bar }) => bar.open },
  { name: "高", value: ({ bar }) => bar.high },
  { name: "低", value: ({ bar }) => bar.low },
  { name: "收", value: ({ bar }) => bar.close },
  { name: "成交量(股)", value: ({ bar }) => bar.volumeShares },
  { name: "成交金額(元)", value: ({ bar }) => bar.turnoverTwd },
];

function indicatorColumns({ id, index, params }: CrosshairInfo["indicators"][number]): Column[] {
  const spec = catalog.indicators.find((s) => s.id === id);
  if (!spec) return [];
  // 價格欄不是預設的收盤時才寫出來，例如 SMA(20,high)
  const shown = spec.params.filter(({ name, type, default: usual }) => type !== "enum" || params[name] !== usual).map(({ name }) => params[name]);
  const title = `${spec.short_name ?? spec.name}${shown.length > 0 ? `(${shown.join(",")})` : ""}`;
  return spec.outputs.map(({ name, label = name }) => ({
    name: `${title}${spec.outputs.length > 1 ? ` ${label}` : ""}${spec.pane === "volume" ? "(股)" : ""}`,
    value: (row) => row.indicators.find((item) => item.index === index)?.values[name],
  }));
}

function columnsOf(row: CrosshairInfo): Column[] {
  return [
    ...BAR_COLUMNS,
    // 分K 才有：標出行情有缺漏的那幾根
    ...(clockOf(row.bar.date) === null ? [] : [{ name: "完整", value: ({ bar }: CrosshairInfo) => (bar.incomplete ? 0 : 1) }]),
    ...row.indicators.flatMap(indicatorColumns),
    ...(row.chips ?? []).flatMap(({ kind }) =>
      CHIPS_FIELDS[kind].map(
        ({ series, name, ratio }): Column => ({
          name: `${CHIPS_NAMES[kind]} ${name}(${ratio ? "%" : "股"})`,
          value: ({ chips }) => chips?.find((item) => item.kind === kind)?.values[series],
        }),
      ),
    ),
    ...(row.compare ?? []).map(({ symbol }): Column => ({ name: `${symbol} 收盤`, value: ({ compare }) => compare?.find((item) => item.symbol === symbol)?.close })),
  ];
}

const cell = (value: string | number | null | undefined): string => {
  if (value === null || value === undefined || (typeof value === "number" && !Number.isFinite(value))) return "";
  const text = String(value);
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
};

/** 各列的指標、籌碼、比較標的相同（同一次 getRows 的結果），欄位以第一列為準。 */
export function toCsv(rows: readonly CrosshairInfo[]): string {
  const [first] = rows;
  if (!first) return BOM;
  const columns = columnsOf(first);
  const lines = [columns.map(({ name }) => cell(name)), ...rows.map((row) => columns.map(({ value }) => cell(value(row))))];
  return `${BOM}${lines.map((line) => `${line.join(",")}\r\n`).join("")}`;
}

export function csvName(of: { symbol: string; interval: ChartInterval; adjust: string; from: string; to: string; replay: boolean }): string {
  const day = (date: string) => date.replaceAll("-", "");
  return `${of.symbol}_${of.interval}_${of.adjust}_${day(of.from)}_${day(of.to)}${of.replay ? "_重播" : ""}.csv`;
}
