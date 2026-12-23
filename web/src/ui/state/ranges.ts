/** 顯示區間：由最後交易日往回推的起始日與適合的週期。 */
import type { DailyInterval } from "../../chart";

export interface Range {
  name: string;
  interval: DailyInterval;
  /** 往回幾個曆月；"ytd"＝當年 1 月 1 日；"all"＝全部。 */
  span: number | "ytd" | "all";
}

export const RANGES: readonly Range[] = [
  { name: "1月", interval: "1d", span: 1 },
  { name: "3月", interval: "1d", span: 3 },
  { name: "6月", interval: "1d", span: 6 },
  { name: "YTD", interval: "1d", span: "ytd" },
  { name: "1年", interval: "1d", span: 12 },
  { name: "5年", interval: "1w", span: 60 },
  { name: "全部", interval: "1mo", span: "all" },
];

/** last 為 YYYY-MM-DD；月底往回落在不存在的日子時取該月最後一天。 */
export function rangeStart(last: string, span: Range["span"]): string {
  if (span === "all") return "0000-01-01";
  const [year, month, day] = last.split("-").map(Number) as [number, number, number];
  if (span === "ytd") return `${year}-01-01`;
  const months = year * 12 + (month - 1) - span;
  const [y, m] = [Math.floor(months / 12), months % 12];
  const lastDay = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  return new Date(Date.UTC(y, m, Math.min(day, lastDay))).toISOString().slice(0, 10);
}
