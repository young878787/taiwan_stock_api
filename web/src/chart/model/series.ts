/**
 * 原始價欄 → 畫面上的 K 棒：復權 → 重採樣 → 剔除沒有成交價的列。
 * 指標與線條一律以這裡產出的序列為準。
 */
import {
  adjustColumns,
  daysToIso,
  forwardFactors,
  isoToDays,
  MISSING_PRICE,
  type AdjustEvent,
  type BarColumns,
  type IntradayColumns,
  type PriceColumns,
} from "../../data";
import type { AdjustView, ChartBar, DailyInterval } from "../port";
import { barMinute, dayOf, sessionKey, sessionMinute, type IntradayInterval } from "./intraday";
import { resample } from "./resample";

export interface SeriesOptions {
  adjust_events: readonly AdjustEvent[];
  provisional_volume_date: string | null;
}

function rawPrices(columns: BarColumns): PriceColumns {
  const scale = (values: Int32Array) =>
    Float64Array.from(values, (v) => (v === MISSING_PRICE ? NaN : v / columns.priceScale));
  return { open: scale(columns.open), high: scale(columns.high), low: scale(columns.low), close: scale(columns.close) };
}

export function buildBars(
  columns: BarColumns,
  meta: SeriesOptions,
  adjust: AdjustView,
  interval: DailyInterval,
): ChartBar[] {
  const prices = adjust === "forward" ? adjustColumns(columns, meta.adjust_events, "forward") : rawPrices(columns);
  const provisional = meta.provisional_volume_date === null ? null : isoToDays(meta.provisional_volume_date);
  const series = resample(
    {
      date: columns.date,
      open: prices.open,
      high: prices.high,
      low: prices.low,
      close: prices.close,
      volumeShares: columns.volumeShares,
      turnoverTwd: columns.turnoverTwd,
    },
    interval,
    provisional,
  );

  const bars: ChartBar[] = [];
  for (let i = 0; i < series.date.length; i++) {
    const open = series.open[i] as number;
    const high = series.high[i] as number;
    const low = series.low[i] as number;
    const close = series.close[i] as number;
    if (Number.isNaN(open) || Number.isNaN(high) || Number.isNaN(low) || Number.isNaN(close)) continue;
    bars.push({
      date: daysToIso(series.date[i] as number),
      firstDate: daysToIso(series.firstDate[i] as number),
      open,
      high,
      low,
      close,
      volumeShares: series.volumeShares[i] as number,
      turnoverTwd: series.turnoverTwd[i] as number,
      provisional: series.provisional[i] as boolean,
    });
  }
  return bars;
}

/** 15 分K → 畫面上的分K；1 小時、4 小時由它合成，任一段有缺漏就標不完整。 */
export function buildIntradayBars(columns: IntradayColumns, events: readonly AdjustEvent[], adjust: AdjustView, interval: IntradayInterval): ChartBar[] {
  const { time, open, high, low, close, volume_shares, complete } = columns;
  const factors = adjust === "forward" ? forwardFactors(Int32Array.from(time, isoToDays), events) : null;
  const bars: ChartBar[] = [];
  for (let i = 0; i < time.length; i++) {
    const from = time[i] as string;
    const date = sessionKey(dayOf(from), barMinute(sessionMinute(from), interval));
    const factor = factors?.[i] ?? 1;
    const [h, l, c] = [(high[i] as number) * factor, (low[i] as number) * factor, (close[i] as number) * factor];
    const current = bars.at(-1);
    if (current?.date === date) {
      current.high = Math.max(current.high, h);
      current.low = Math.min(current.low, l);
      current.close = c;
      current.volumeShares += volume_shares[i] as number;
      if (!complete[i]) current.incomplete = true;
      continue;
    }
    bars.push({
      date,
      firstDate: date,
      open: (open[i] as number) * factor,
      high: h,
      low: l,
      close: c,
      volumeShares: volume_shares[i] as number,
      turnoverTwd: NaN,
      provisional: false,
      ...(!complete[i] && { incomplete: true }),
    });
  }
  return bars;
}

const sameBar = (a: ChartBar, b: ChartBar): boolean =>
  a.date === b.date &&
  a.close === b.close &&
  a.high === b.high &&
  a.low === b.low &&
  a.open === b.open &&
  Object.is(a.volumeShares, b.volumeShares) &&
  Object.is(a.turnoverTwd, b.turnoverTwd) &&
  a.provisional === b.provisional &&
  a.incomplete === b.incomplete;

/**
 * 只有最後一根變動、或後面多了幾根時，回傳從第幾根起要更新；其他情況（歷史變了、變短、最後一根換了日期）
 * 回傳 null，要整批重畫。
 */
export function changedFrom(previous: readonly ChartBar[], next: readonly ChartBar[]): number | null {
  const last = previous.length - 1;
  if (last < 0 || next.length < previous.length) return null;
  for (let i = 0; i < last; i++) if (!sameBar(previous[i] as ChartBar, next[i] as ChartBar)) return null;
  const [before, after] = [previous[last] as ChartBar, next[last] as ChartBar];
  if (before.date !== after.date) return null;
  return sameBar(before, after) ? previous.length : last;
}

/**
 * 時間鍵 → 圖表時間戳的固定對映：分K 把台北時刻當成 UTC（圖表時區固定 UTC）；日、週、月 K 取 UTC 正午，
 * 任何 ±11 小時內的時區換算仍落在同一天。
 */
export const barTimestamp = (key: string): number => Date.parse(key.length > 10 ? `${key}:00Z` : `${key}T12:00:00Z`);
