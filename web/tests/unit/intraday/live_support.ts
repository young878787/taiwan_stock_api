import type { BarColumns, IntradayBarsResponse, LiveQuote, LiveQuotesResponse, SymbolMeta } from "../../../src/data";
import { isoToDays } from "../../../src/data";

export function dailyOf(rows: [string, number][]): BarColumns {
  const price = (offset: number) => Int32Array.from(rows, ([, close]) => Math.round((close + offset) * 100));
  return {
    n: rows.length,
    priceScale: 100,
    date: Int32Array.from(rows, ([date]) => isoToDays(date)),
    open: price(0),
    high: price(1),
    low: price(-1),
    close: price(0),
    volumeShares: Float64Array.from(rows, () => 1_000_000),
    turnoverTwd: Float64Array.from(rows, () => 1e8),
  };
}

export const metaOf = (last_date: string, adjust_events: SymbolMeta["adjust_events"] = []): SymbolMeta => ({
  schema_version: 1,
  symbol: "2330",
  name: "測試",
  market: "TSE",
  category: "stock",
  tick_rule: "stock",
  last_date,
  provisional_volume_date: null,
  data_version: `${last_date}+00000000`,
  chunks: [],
  adjust_events,
});

export const quoteAt = (clock: string, changes: Partial<LiveQuote> = {}): LiveQuote => ({
  symbol: "2330",
  date: "2026-12-23",
  time: `2026-12-23T${clock}:00+08:00`,
  open: 101,
  high: 104,
  low: 100,
  close: 103,
  base: 100,
  prev_close: 100,
  volume_shares: 500_000,
  bar: { time: `2026-12-23T${clock.slice(0, 3)}${String(Math.floor(Number(clock.slice(3)) / 15) * 15).padStart(2, "0")}`, open: 102, high: 104, low: 102, close: 103, volume_shares: 50_000, complete: true },
  ...changes,
});

export const documentOf = (quotes: LiveQuote[], status: Partial<LiveQuotesResponse["status"]> = {}): LiveQuotesResponse => ({
  schema_version: 1,
  status: { state: "live", reason: null, as_of: "2026-12-23T10:21:05+08:00", delay_s: 5, ...status },
  quotes,
});

/** 每列：時間、開、高、低、收、量、完整。 */
export function intradayOf(rows: [string, number, number, number, number, number, boolean?][], live_date: string | null = null): IntradayBarsResponse {
  return {
    schema_version: 1,
    symbol: "2330",
    interval: "15m",
    data_version: "2026-12-22+00000000",
    live_date,
    columns: {
      time: rows.map((r) => r[0]),
      open: rows.map((r) => r[1]),
      high: rows.map((r) => r[2]),
      low: rows.map((r) => r[3]),
      close: rows.map((r) => r[4]),
      volume_shares: rows.map((r) => r[5]),
      complete: rows.map((r) => r[6] ?? true),
    },
  };
}
