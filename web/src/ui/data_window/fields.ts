/** 一根 K 棒的全部數值，整理成資料視窗的列；欄位名稱與 CSV 共用。 */
import type { AdjustView, ChipsKind, ChipsSeries, CrosshairInfo } from "../../chart";
import { timeText } from "../../chart/model/intraday";
import { catalog } from "../../indicators/catalog";
import { CHIPS_NAMES, indicatorName } from "../format/labels";
import { directionOf, formatNumber, formatPercent, formatPrice, formatSigned, type Direction, type QuoteMeta } from "../format/quote";

export interface Field {
  name: string;
  text: string;
  tone?: Direction;
  /** 指標線、比較標的在圖上的顏色。 */
  color?: string;
}

export interface FieldGroup {
  title: string;
  fields: Field[];
}

/** 籌碼序列的名稱，依顯示順序；ratio＝百分比，其餘單位為股。 */
export const CHIPS_FIELDS: Record<ChipsKind, readonly { series: ChipsSeries; name: string; ratio?: boolean }[]> = {
  institutional: [
    { series: "total", name: "合計" },
    { series: "foreign", name: "外資" },
    { series: "investment_trust", name: "投信" },
    { series: "dealer", name: "自營商" },
  ],
  margin: [
    { series: "margin_balance", name: "融資餘額" },
    { series: "short_balance", name: "融券餘額" },
    { series: "short_ratio", name: "券資比", ratio: true },
  ],
};

const YI = 100_000_000;
const known = (value: number): number | null => (Number.isNaN(value) ? null : value);
const lots = (shares: number | null | undefined, signed = false): string => {
  const value = shares == null ? null : shares / 1000;
  // 不足 1 張的零星量不能顯示成 0
  return formatNumber(value, value !== null && value !== 0 && Math.abs(value) < 1 ? 3 : 0, signed);
};

function priceFields({ bar, base, change, changePct }: CrosshairInfo, adjust: AdjustView, rule: QuoteMeta["tick_rule"]): Field[] {
  // 前復權的價格不落在升降單位上，固定兩位
  const price = (value: number) => (adjust === "forward" ? formatNumber(value, 2) : formatPrice(value, rule, bar.date));
  const tone = directionOf(change);
  const turnover = known(bar.turnoverTwd);
  return [
    { name: "日期", text: bar.firstDate === bar.date ? timeText(bar.date) : `${bar.firstDate}～${bar.date}` },
    ...(bar.incomplete ? [{ name: "資料", text: "不完整（行情有缺漏）" }] : []),
    { name: "開", text: price(bar.open) },
    { name: "高", text: price(bar.high) },
    { name: "低", text: price(bar.low) },
    { name: "收", text: price(bar.close), tone },
    { name: "漲跌", text: adjust === "forward" ? formatNumber(change, 2, true) : formatSigned(change, rule, bar.date, [bar.close, base]), tone },
    { name: "漲跌幅", text: formatPercent(changePct), tone },
    { name: "振幅", text: base === null ? "—" : `${(((bar.high - bar.low) / base) * 100).toFixed(2)}%` },
    { name: "成交量（張）", text: lots(known(bar.volumeShares)) },
    { name: "成交金額（億元）", text: formatNumber(turnover === null ? null : turnover / YI, 2) },
  ];
}

export function fieldsOf(info: CrosshairInfo, adjust: AdjustView, rule: QuoteMeta["tick_rule"]): FieldGroup[] {
  const single: Field[] = [];
  const groups: FieldGroup[] = [];
  for (const indicator of info.indicators) {
    const spec = catalog.indicators.find(({ id }) => id === indicator.id);
    if (!spec) continue;
    const volume = spec.pane === "volume";
    const fields = spec.outputs.map(({ name, label = name }): Field => {
      const value = indicator.values[name] ?? null;
      const color = indicator.colors[name];
      return { name: label, text: volume ? lots(value) : formatNumber(value, 2), ...(color && { color }) };
    });
    const [only] = fields;
    if (fields.length === 1 && only) single.push({ ...only, name: indicatorName(indicator) });
    else groups.push({ title: `${indicatorName(indicator)}${volume ? "（張）" : ""}`, fields });
  }
  const chips = (info.chips ?? []).map(({ kind, values, missingDays }): FieldGroup => ({
    title: `${CHIPS_NAMES[kind]}（張）${missingDays > 0 ? `缺 ${missingDays} 日` : ""}`,
    fields: CHIPS_FIELDS[kind].map(({ series, name, ratio }) => {
      const value = values[series] ?? null;
      if (ratio) return { name, text: value === null ? "—" : `${value.toFixed(2)}%` };
      return kind === "institutional" ? { name, text: lots(value, true), tone: directionOf(value) } : { name, text: lots(value) };
    }),
  }));
  const compare = (info.compare ?? []).map(({ symbol, color, changePct }): Field => ({ name: symbol, text: formatPercent(changePct), tone: directionOf(changePct), color }));
  return [
    { title: "行情", fields: priceFields(info, adjust, rule) },
    { title: "指標", fields: single },
    ...groups,
    ...chips,
    { title: "比較", fields: compare },
  ].filter(({ fields }) => fields.length > 0);
}
