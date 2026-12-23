/** 盤中行情併入既有資料：日K 的當日暫時棒、分K 的最後一根、自選清單的行情。純函式。 */
import { daysToIso, isoToDays, type BarColumns, type IntradayBarsResponse, type LiveQuote, type SymbolMeta } from "../../data";
import type { QuoteItem } from "../watchlist/arrange";

/** 自選清單的一列；liveAt＝盤中行情的時刻（HH:MM），收盤資料沒有。 */
export type ListedQuote = QuoteItem & { liveAt?: string };

/** 行情的時刻 HH:MM。 */
export const clockText = (time: string): string => time.slice(11, 16);

/**
 * 日K 併入今天。只在兩個條件都成立時才畫，否則回傳 null（維持庫內資料）：
 * 今天有完整的開高低收；庫內最後一根就是前一交易日（收盤和 prev_close 相同），不然漲跌會算錯對象。
 *
 * 來源的基準價和前收不同＝今天除權息；官方事件要盤後才入庫，先補一筆臨時的，前復權與漲跌才正確。
 */
export function withToday(columns: BarColumns, meta: SymbolMeta, quote: LiveQuote | undefined): { bars: BarColumns; meta: SymbolMeta } | null {
  const last = columns.n - 1;
  if (!quote || last < 0 || quote.date <= daysToIso(columns.date[last] as number)) return null;
  const { open, high, low, close, base, prev_close } = quote;
  if (open === null || high === null || low === null || close === null || prev_close === null) return null;
  const scaled = (price: number) => Math.round(price * columns.priceScale);
  if (scaled(prev_close) !== columns.close[last]) return null;

  const ints = (values: Int32Array, value: number) => {
    const out = new Int32Array(columns.n + 1);
    out.set(values);
    out[columns.n] = value;
    return out;
  };
  const floats = (values: Float64Array, value: number) => {
    const out = new Float64Array(columns.n + 1);
    out.set(values);
    out[columns.n] = value;
    return out;
  };
  const known = meta.adjust_events.some((e) => e.ex_date === quote.date);
  const adjusted = base !== null && scaled(base) !== scaled(prev_close) && !known;
  return {
    bars: {
      n: columns.n + 1,
      priceScale: columns.priceScale,
      date: ints(columns.date, isoToDays(quote.date)),
      open: ints(columns.open, scaled(open)),
      high: ints(columns.high, scaled(high)),
      low: ints(columns.low, scaled(low)),
      close: ints(columns.close, scaled(close)),
      volumeShares: floats(columns.volumeShares, quote.volume_shares),
      turnoverTwd: floats(columns.turnoverTwd, NaN),
    },
    meta: {
      ...meta,
      provisional_volume_date: quote.date,
      ...(adjusted && { adjust_events: [...meta.adjust_events, { ex_date: quote.date, kind: "other" as const, prev_close, ref_price: base }] }),
    },
  };
}

type Intraday = Pick<IntradayBarsResponse, "live_date" | "columns">;

/** 分K 併入目前這根：同一時刻取代、較新的接在後面。沒有改變時回傳原物件。 */
export function mergeLiveBar<T extends Intraday>(data: T, quote: LiveQuote): T {
  const { bar } = quote;
  if (!bar) return data;
  const { columns } = data;
  const last = columns.time.length - 1;
  const latest = columns.time[last] ?? "";
  // 當天已核對入庫：以正本為準
  if (bar.time < latest || (latest.startsWith(quote.date) && data.live_date === null)) return data;
  const same = bar.time === latest;
  if (
    same &&
    columns.open[last] === bar.open &&
    columns.high[last] === bar.high &&
    columns.low[last] === bar.low &&
    columns.close[last] === bar.close &&
    columns.volume_shares[last] === bar.volume_shares &&
    columns.complete[last] === bar.complete
  )
    return data;
  const put = <V>(values: readonly V[], value: V): V[] => [...(same ? values.slice(0, -1) : values), value];
  return {
    ...data,
    live_date: quote.date,
    columns: {
      time: put(columns.time, bar.time),
      open: put(columns.open, bar.open),
      high: put(columns.high, bar.high),
      low: put(columns.low, bar.low),
      close: put(columns.close, bar.close),
      volume_shares: put(columns.volume_shares, bar.volume_shares),
      complete: put(columns.complete, bar.complete),
    },
  };
}

/** 自選清單：比收盤資料新的盤中行情蓋上去。 */
export function overlayQuotes(items: ReadonlyMap<string, QuoteItem>, live: ReadonlyMap<string, LiveQuote>): ReadonlyMap<string, ListedQuote> {
  if (live.size === 0) return items;
  const merged = new Map<string, ListedQuote>(items);
  for (const { symbol, date, time, close, base, prev_close, volume_shares } of live.values()) {
    const item = items.get(symbol);
    if (close === null || (item && item.date >= date)) continue;
    const change = base === null ? null : Math.round((close - base) * 10_000) / 10_000;
    merged.set(symbol, {
      symbol,
      date,
      close,
      base,
      change,
      change_pct: change === null || base === null ? null : (change / base) * 100,
      volume_shares,
      avg_volume_30d_shares: item?.avg_volume_30d_shares ?? null,
      ex_dividend: base !== null && prev_close !== null && base !== prev_close,
      provisional: true,
      liveAt: clockText(time),
    });
  }
  return merged;
}
