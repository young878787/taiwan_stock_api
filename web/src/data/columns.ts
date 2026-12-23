/** 欄式日K（資料層的主要形式）與日期、圖表列的換算。 */
import { MISSING_PRICE } from "./kbr1";
import type { IntradayBarsResponse, LiveQuotesResponse } from "./types/market";

/** 15 分K（欄式，原始價）。 */
export type IntradayColumns = IntradayBarsResponse["columns"];
/** 一檔的盤中行情。 */
export type LiveQuote = LiveQuotesResponse["quotes"][number];

export interface BarColumns {
  n: number;
  priceScale: number;
  /** 自 1970-01-01 起的日數，嚴格遞增。 */
  date: Int32Array;
  /** 價格 × priceScale；缺值 = MISSING_PRICE。 */
  open: Int32Array;
  high: Int32Array;
  low: Int32Array;
  close: Int32Array;
  /** 股；缺值 = NaN。 */
  volumeShares: Float64Array;
  /** 元；缺值 = NaN。 */
  turnoverTwd: Float64Array;
}

/** 復權後（或任何以「元」表示）的價格欄；缺值 = NaN。 */
export interface PriceColumns {
  open: Float64Array;
  high: Float64Array;
  low: Float64Array;
  close: Float64Array;
}

/** 給圖表用的一列：價格單位元、量為股、缺值 null。 */
export interface BarRow {
  /** 交易日 UTC 零時的毫秒數。 */
  timestamp: number;
  date: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volume: number | null;
  turnover: number | null;
}

const DAY_MS = 86_400_000;

/** 帶時刻的時間鍵（分K）只取日期。 */
export const isoToDays = (iso: string): number => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`) / DAY_MS;

export const daysToIso = (days: number): string => new Date(days * DAY_MS).toISOString().slice(0, 10);

export function emptyColumns(): BarColumns {
  return {
    n: 0,
    priceScale: 100,
    date: new Int32Array(0),
    open: new Int32Array(0),
    high: new Int32Array(0),
    low: new Int32Array(0),
    close: new Int32Array(0),
    volumeShares: new Float64Array(0),
    turnoverTwd: new Float64Array(0),
  };
}

/** 串接較舊（hist）與較新（tail）兩段；兩段日期必須不重疊且依序。 */
export function concatColumns(older: BarColumns, newer: BarColumns): BarColumns {
  if (older.n === 0) return newer;
  if (newer.n === 0) return older;
  const last = older.date[older.n - 1] as number;
  const first = newer.date[0] as number;
  if (first <= last) throw new Error(`分塊日期重疊或倒序：${daysToIso(last)} 之後接 ${daysToIso(first)}`);

  const n = older.n + newer.n;
  const join = <T extends Int32Array | Float64Array>(out: T, a: T, b: T): T => {
    out.set(a);
    out.set(b, older.n);
    return out;
  };
  return {
    n,
    priceScale: older.priceScale,
    date: join(new Int32Array(n), older.date, newer.date),
    open: join(new Int32Array(n), older.open, newer.open),
    high: join(new Int32Array(n), older.high, newer.high),
    low: join(new Int32Array(n), older.low, newer.low),
    close: join(new Int32Array(n), older.close, newer.close),
    volumeShares: join(new Float64Array(n), older.volumeShares, newer.volumeShares),
    turnoverTwd: join(new Float64Array(n), older.turnoverTwd, newer.turnoverTwd),
  };
}

/** 欄式 → 圖表列。傳入 prices（例如前復權結果）時以它取代原始開高低收。 */
export function columnsToRows(columns: BarColumns, prices?: PriceColumns): BarRow[] {
  const price = (key: keyof PriceColumns, i: number): number | null => {
    if (prices) {
      const value = prices[key][i] as number;
      return Number.isNaN(value) ? null : value;
    }
    const raw = columns[key][i] as number;
    return raw === MISSING_PRICE ? null : raw / columns.priceScale;
  };
  const amount = (value: number): number | null => (Number.isNaN(value) ? null : value);

  return Array.from({ length: columns.n }, (_, i) => {
    const days = columns.date[i] as number;
    return {
      timestamp: days * DAY_MS,
      date: daysToIso(days),
      open: price("open", i),
      high: price("high", i),
      low: price("low", i),
      close: price("close", i),
      volume: amount(columns.volumeShares[i] as number),
      turnover: amount(columns.turnoverTwd[i] as number),
    };
  });
}
