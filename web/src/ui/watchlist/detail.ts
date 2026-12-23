/**
 * 詳情卡的內容（純函式）。所有數字都從這裡出來，asOf 有值時（重播）只用該日（含）以前的資料：
 * 日K、除權息事件、籌碼都先裁切再計算，不會洩漏之後的行情。
 */
import { adjustColumns, daysToIso, isoToDays, type BarColumns, type ChipsResponse, type SymbolMeta } from "../../data";
import { quoteOf, type Quote } from "../format/quote";

export interface Range {
  low: number;
  high: number;
  close: number;
  /** close 在區間的位置，0～1；高低相同時為 0.5。 */
  position: number;
}

export interface Detail {
  quote: Quote;
  provisional: boolean;
  /** 當日量 ÷ 前 30 個交易日均量。 */
  volumeRatio: number | null;
  /** 當日高低，原始價。 */
  day: Range | null;
  /** 近 52 週高低，前復權。 */
  year: Range | null;
  /** 歷史不足 52 週時，實際起點。 */
  yearSince: string | null;
}

const YEAR_DAYS = 364;

function until(columns: BarColumns, asOf: string | null): BarColumns {
  if (asOf === null) return columns;
  const limit = isoToDays(asOf);
  let n = columns.n;
  while (n > 0 && (columns.date[n - 1] as number) > limit) n--;
  return slice(columns, 0, n);
}

function slice(columns: BarColumns, from: number, to: number): BarColumns {
  const { date, open, high, low, close, volumeShares, turnoverTwd } = columns;
  return {
    n: to - from,
    priceScale: columns.priceScale,
    date: date.subarray(from, to),
    open: open.subarray(from, to),
    high: high.subarray(from, to),
    low: low.subarray(from, to),
    close: close.subarray(from, to),
    volumeShares: volumeShares.subarray(from, to),
    turnoverTwd: turnoverTwd.subarray(from, to),
  };
}

function range(low: number | null, high: number | null, close: number | null): Range | null {
  if (low === null || high === null || close === null) return null;
  const position = high > low ? Math.min(1, Math.max(0, (close - low) / (high - low))) : 0.5;
  return { low, high, close, position };
}

export function detailOf(
  source: { columns: BarColumns; meta: Pick<SymbolMeta, "tick_rule" | "adjust_events" | "provisional_volume_date"> },
  asOf: string | null,
): Detail | null {
  const columns = until(source.columns, asOf);
  const quote = quoteOf(columns, source.meta);
  if (!quote) return null;

  const start = (columns.date[columns.n - 1] as number) - YEAR_DAYS;
  let from = columns.n - 1;
  while (from > 0 && (columns.date[from - 1] as number) >= start) from--;
  const window = slice(columns, from, columns.n);
  // 前復權以最後一天的價格為準：之後才生效的事件不套用
  const events = source.meta.adjust_events.filter((e) => e.ex_date <= quote.date);
  const adjusted = adjustColumns(window, events, "forward");
  const extreme = (values: Float64Array, pick: (...v: number[]) => number) =>
    values.reduce<number | null>((best, v) => (Number.isFinite(v) ? (best === null ? v : pick(best, v)) : best), null);
  const { volumeShares, avgVolume30dShares } = quote;
  return {
    quote,
    provisional: source.meta.provisional_volume_date === quote.date,
    volumeRatio: volumeShares !== null && avgVolume30dShares ? volumeShares / avgVolume30dShares : null,
    day: range(quote.low, quote.high, quote.close),
    year: range(extreme(adjusted.low, Math.min), extreme(adjusted.high, Math.max), quote.close),
    // 起點前一週內就有資料時視為完整（連假不算不足）
    yearSince: from === 0 && (columns.date[0] as number) > start + 14 ? daysToIso(columns.date[0] as number) : null,
  };
}

type Chips<K extends ChipsResponse["kind"]> = Extract<ChipsResponse, { kind: K }>["columns"];
export type Institutional = Chips<"institutional">;
export type Margin = Chips<"margin">;

/** 一個項目近幾日的變化（由舊到新，最後一筆是最近一日）。單位股。 */
export interface Flow {
  name: string;
  /** 融資融券：最近一日餘額；法人沒有餘額。 */
  balance?: number | null;
  days: { date: string; value: number | null }[];
}

export interface FlowTable {
  /** 最近一筆資料的日期；沒有任何資料時為 null。 */
  date: string | null;
  rows: Flow[];
}

const FLOW_DAYS = 5;

const visible = (dates: readonly string[], asOf: string | null): number =>
  asOf === null ? dates.length : dates.filter((date) => date <= asOf).length;

export function institutionalFlows(columns: Institutional | null, asOf: string | null): FlowTable {
  const end = columns ? visible(columns.date, asOf) : 0;
  const start = Math.max(0, end - FLOW_DAYS);
  const net = (buy: readonly (number | null)[], sell: readonly (number | null)[]) =>
    buy.slice(start, end).map((b, i) => {
      const s = sell[start + i] ?? null;
      return b === null || s === null ? null : b - s;
    });
  const foreign = columns ? net(columns.foreign_buy, columns.foreign_sell) : [];
  const trust = columns ? net(columns.investment_trust_buy, columns.investment_trust_sell) : [];
  const dealer = columns ? net(columns.dealer_buy, columns.dealer_sell) : [];
  const total = foreign.map((f, i) => {
    const [t, d] = [trust[i] ?? null, dealer[i] ?? null];
    return f === null || t === null || d === null ? null : f + t + d;
  });
  const days = (values: (number | null)[]) => values.map((value, i) => ({ date: columns?.date[start + i] ?? "", value }));
  return {
    date: columns?.date[end - 1] ?? null,
    rows: [
      { name: "外資", days: days(foreign) },
      { name: "投信", days: days(trust) },
      { name: "自營商", days: days(dealer) },
      { name: "合計", days: days(total) },
    ],
  };
}

/** 融資融券：餘額與較前一筆資料的增減。 */
export function marginFlows(columns: Margin | null, asOf: string | null): FlowTable {
  const end = columns ? visible(columns.date, asOf) : 0;
  const start = Math.max(1, end - FLOW_DAYS);
  const row = (name: string, balances: readonly (number | null)[]): Flow => ({
    name,
    balance: balances[end - 1] ?? null,
    days: balances.slice(start, Math.max(start, end)).map((now, i) => {
      const before = balances[start + i - 1] ?? null;
      return { date: columns?.date[start + i] ?? "", value: now === null || before === null ? null : now - before };
    }),
  });
  return {
    date: columns?.date[end - 1] ?? null,
    rows: [row("融資", columns?.margin_balance ?? []), row("融券", columns?.short_balance ?? [])],
  };
}

const shift = (date: string, days: number) => daysToIso(isoToDays(date) + days);

/** 查詢範圍：最近 6 筆只需往前 30 天（跨春節也夠）；重播時一次取整年，逐日播放不必每天重查。 */
export const chipsRange = (last: string, asOf: string | null): { start: string; end?: string } =>
  asOf === null ? { start: shift(last, -30) } : { start: shift(`${asOf.slice(0, 4)}-01-01`, -30), end: `${asOf.slice(0, 4)}-12-31` };

/** 市值快照日：重播時取當月 1 日（不晚於 asOf），同一個月只查一次。 */
export const capDate = (asOf: string | null): string | null => (asOf === null ? null : `${asOf.slice(0, 7)}-01`);

/** 快照每月一個，重播又取當月 1 日以前的那個：正常最多差兩個月多。更舊代表資料沒補齊，不能當成當時的市值。 */
const CAP_MAX_AGE_DAYS = 75;

/** 快照能不能代表 quoteDate 的市值；重播時也不得晚於 asOf。 */
export const capUsable = (snapshot: string, quoteDate: string, asOf: string | null): boolean =>
  (asOf === null || snapshot <= asOf) && isoToDays(asOf ?? quoteDate) - isoToDays(snapshot) <= CAP_MAX_AGE_DAYS;

/** 元 → 「28.1 兆」「3,204 億」「8.7 億」。 */
export function formatCap(twd: number): string {
  if (twd >= 1e12) return `${(twd / 1e12).toFixed(2)} 兆`;
  const yi = twd / 1e8;
  return `${yi >= 100 ? Math.round(yi).toLocaleString("en-US") : yi.toFixed(1)} 億`;
}
