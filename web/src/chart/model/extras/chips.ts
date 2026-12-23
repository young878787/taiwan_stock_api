/**
 * 籌碼副圖的數值：日頻的買進／賣出、餘額 → 每根 K 棒一列。
 *
 * - 買賣超＝買進−賣出，任一缺值即缺值；三大法人合計任一缺值即缺值。
 * - 券資比＝融券餘額÷融資餘額×100，融資餘額為 0 時缺值。
 * - 週、月 K：買賣超把桶內有值的日子加總；餘額與券資比取桶內最後一個有值日。
 */
import { isoToDays, MISSING_PRICE, type BarColumns } from "../../../data";
import type { ChartBar, DailyInterval, ChipsKind, ChipsPane, ChipsSeries } from "../../port";

export const CHIPS_SERIES: Record<ChipsKind, readonly ChipsSeries[]> = {
  institutional: ["total", "foreign", "investment_trust", "dealer"],
  margin: ["margin_balance", "short_balance", "short_ratio"],
};

type Values = readonly (number | null)[];

export interface ChipsSource {
  kind: ChipsKind;
  /** 自 1970-01-01 起的日數，遞增。 */
  days: readonly number[];
  series: Partial<Record<ChipsSeries, Values>>;
}

export interface ChipsRow {
  values: Partial<Record<ChipsSeries, number | null>>;
  /** 週、月 K：桶內有成交但所選序列沒有值的日數。日 K 一律 0。 */
  missingDays: number;
  /** 只在最後一根、且所選序列還沒公布到最後交易日時：最後一個有值的日期（日數）。 */
  through?: number;
}

const combine = (a: Values, b: Values, compute: (x: number, y: number) => number | null): Values =>
  a.map((x, i) => {
    const y = b[i] ?? null;
    return x === null || y === null ? null : compute(x, y);
  });

export function chipsSource({ kind, data }: Pick<ChipsPane, "kind" | "data">): ChipsSource {
  if (!data) return { kind, days: [], series: {} };
  const days = data.date.map(isoToDays);
  if ("foreign_buy" in data) {
    const net = (buy: Values, sell: Values) => combine(buy, sell, (x, y) => x - y);
    const foreign = net(data.foreign_buy, data.foreign_sell);
    const trust = net(data.investment_trust_buy, data.investment_trust_sell);
    const dealer = net(data.dealer_buy, data.dealer_sell);
    const add = (a: Values, b: Values) => combine(a, b, (x, y) => x + y);
    return { kind, days, series: { total: add(add(foreign, trust), dealer), foreign, investment_trust: trust, dealer } };
  }
  const { margin_balance, short_balance } = data;
  const short_ratio = combine(short_balance, margin_balance, (short, margin) => (margin === 0 ? null : (short / margin) * 100));
  return { kind, days, series: { margin_balance, short_balance, short_ratio } };
}

export interface ChipsContext {
  bars: readonly ChartBar[];
  interval: DailyInterval;
  /** 完整日 K：判斷桶內哪些日子有成交。 */
  columns: BarColumns | null;
  /** 重播日；之後的籌碼一律不得使用。 */
  asOf: string | null;
}

/** 與 bars 等長。series＝圖上所選的序列（缺日與公布進度以它為準）。 */
export function chipsRows(source: ChipsSource, selected: ChipsSeries, { bars, interval, columns, asOf }: ChipsContext): ChipsRow[] {
  const limit = asOf === null ? Infinity : isoToDays(asOf);
  let end = source.days.length;
  while (end > 0 && (source.days[end - 1] as number) > limit) end--;

  const names = CHIPS_SERIES[source.kind];
  const summed = source.kind === "institutional";
  let at = 0;
  let row = 0;
  const rows = bars.map((bar): ChipsRow => {
    const [first, last] = [isoToDays(bar.firstDate), isoToDays(bar.date)];
    const values: ChipsRow["values"] = Object.fromEntries(names.map((name) => [name, null]));
    const present = new Set<number>();
    while (at < end && (source.days[at] as number) < first) at++;
    for (; at < end && (source.days[at] as number) <= last; at++) {
      for (const name of names) {
        const value = source.series[name]?.[at] ?? null;
        if (value === null) continue;
        values[name] = summed ? (values[name] ?? 0) + value : value;
        if (name === selected) present.add(source.days[at] as number);
      }
    }
    let missingDays = 0;
    if (interval !== "1d" && columns) {
      while (row < columns.n && (columns.date[row] as number) < first) row++;
      for (; row < columns.n && (columns.date[row] as number) <= last; row++) {
        if (columns.close[row] !== MISSING_PRICE && !present.has(columns.date[row] as number)) missingDays++;
      }
    }
    return { values, missingDays };
  });

  const latest = rows.at(-1);
  const lastBar = bars.at(-1);
  if (latest && lastBar) {
    const chosen = source.series[selected];
    let through = end - 1;
    while (through >= 0 && (chosen?.[through] ?? null) === null) through--;
    const day = source.days[through];
    if (day !== undefined && day < isoToDays(lastBar.date)) latest.through = day;
  }
  return rows;
}
