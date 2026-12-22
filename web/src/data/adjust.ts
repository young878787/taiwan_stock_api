/**
 * 復權（D3、D7；樣本 contracts/fixtures/adjust/）。正本與分塊只放原始價。
 *
 * 事件比值 r = ref_price / prev_close。
 * - 前復權（畫面切換，最新價＝真實價）：因子 = Π r，取 ex_date 晚於該日的事件。
 * - 向後復權（最早價＝真實價）：因子 = Π 1/r，取 ex_date 不晚於該日的事件。
 * 開高低收同乘一個因子；成交量與金額不調整（v1 不做股數還原）。
 */
import { isoToDays, type BarColumns, type PriceColumns } from "./columns";
import { MISSING_PRICE } from "./kbr1";
import type { SymbolMeta } from "./types/market";

type MetaEvent = SymbolMeta["adjust_events"][number];
/** 復權只用日期與價格；kind 供標記顯示。 */
export type AdjustEvent = Pick<MetaEvent, "ex_date" | "prev_close" | "ref_price"> & Partial<Pick<MetaEvent, "kind">>;
export type AdjustMode = "forward" | "backward";

export interface AdjustedColumns extends PriceColumns {
  factor: Float64Array;
}

/** 依事件建立「日數 → 因子」函式；事件可任意順序。 */
function factorAt(events: readonly AdjustEvent[], mode: AdjustMode): (days: number) => number {
  const sorted = events
    .map((e) => {
      if (e.prev_close <= 0 || e.ref_price <= 0) throw new Error(`除權息事件價格必須為正：${e.ex_date}`);
      return { day: isoToDays(e.ex_date), ratio: e.ref_price / e.prev_close };
    })
    .sort((a, b) => a.day - b.day);
  if (sorted.some((e, i) => i > 0 && e.day === sorted[i - 1]?.day)) {
    throw new Error("同一標的同一 ex_date 只能有一筆事件");
  }

  // cumulative[k]：前復權＝第 k 筆（含）之後的 r 連乘；向後復權＝前 k 筆的 1/r 連乘
  const cumulative = new Float64Array(sorted.length + 1).fill(1);
  const at = (k: number) => cumulative[k] as number;
  if (mode === "forward") {
    for (const [k, e] of [...sorted.entries()].reverse()) cumulative[k] = at(k + 1) * e.ratio;
  } else {
    for (const [k, e] of sorted.entries()) cumulative[k + 1] = at(k) * (1 / e.ratio);
  }

  return (days) => {
    let low = 0;
    let high = sorted.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if ((sorted[mid] as { day: number }).day <= days) low = mid + 1;
      else high = mid;
    }
    return at(low);
  };
}

export const forwardFactors = (dates: Int32Array, events: readonly AdjustEvent[]): Float64Array =>
  Float64Array.from(dates, factorAt(events, "forward"));

export const backwardFactors = (dates: Int32Array, events: readonly AdjustEvent[]): Float64Array =>
  Float64Array.from(dates, factorAt(events, "backward"));

/** 原始價欄 → 復權後開高低收（元）與每根因子。 */
export function adjustColumns(columns: BarColumns, events: readonly AdjustEvent[], mode: AdjustMode): AdjustedColumns {
  const factor = mode === "forward" ? forwardFactors(columns.date, events) : backwardFactors(columns.date, events);
  const apply = (raw: Int32Array): Float64Array =>
    Float64Array.from(factor, (f, i) => {
      const value = raw[i] as number;
      return value === MISSING_PRICE ? NaN : (value / columns.priceScale) * f;
    });
  return { factor, open: apply(columns.open), high: apply(columns.high), low: apply(columns.low), close: apply(columns.close) };
}

/** 線條錨點（原始價）→ 前復權畫面上的價格。錨點日期不必是 K 棒日。 */
export const rawToForward = (priceRaw: number, date: string, events: readonly AdjustEvent[]): number =>
  priceRaw * factorAt(events, "forward")(isoToDays(date));

/** 前復權畫面上的價格 → 要儲存的原始價。 */
export const forwardToRaw = (priceForward: number, date: string, events: readonly AdjustEvent[]): number =>
  priceForward / factorAt(events, "forward")(isoToDays(date));
