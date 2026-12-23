/**
 * 原始價欄 → 畫面上的 K 棒：復權 → 重採樣 → 剔除沒有成交價的列。
 * 指標與線條一律以這裡產出的序列為準。
 */
import {
  adjustColumns,
  daysToIso,
  isoToDays,
  MISSING_PRICE,
  type AdjustEvent,
  type BarColumns,
  type PriceColumns,
} from "../../data";
import type { AdjustView, ChartBar, DailyInterval } from "../port";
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

/**
 * 時間鍵 → 圖表時間戳的固定對映：分K 把台北時刻當成 UTC（圖表時區固定 UTC）；日、週、月 K 取 UTC 正午，
 * 任何 ±11 小時內的時區換算仍落在同一天。
 */
export const barTimestamp = (key: string): number => Date.parse(key.length > 10 ? `${key}:00Z` : `${key}T12:00:00Z`);
