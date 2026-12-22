/** 最新行情與顯示格式。價格小數依升降單位；量以張（不足 1 張顯示股）；缺值一律「—」。 */
import { daysToIso, MISSING_PRICE, type BarColumns, type SymbolMeta } from "../../data";
import { thousands } from "../../chart/model/drawing/position";
import { tickSize, type TickRule } from "../../chart/model/ticks";

export const MISSING = "—";

export type Direction = "up" | "down" | "flat";

export interface Quote {
  /** 最後一列的交易日。 */
  date: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volumeShares: number | null;
  turnoverTwd: number | null;
  /** 該日之前 30 個交易日的平均量（不含當日）；不足或有缺值為 null。 */
  avgVolume30dShares: number | null;
  /** 漲跌比較基準：前一交易日收盤；除權息日為參考價。 */
  base: number | null;
  change: number | null;
  changePct: number | null;
  direction: Direction;
  /** 基準取自除權息參考價。 */
  exDividend: boolean;
}

export type QuoteMeta = Pick<SymbolMeta, "tick_rule" | "adjust_events">;

const AVERAGE_ROWS = 30;

function averageVolume(volumes: Float64Array): number | null {
  const end = volumes.length - 1;
  const window = volumes.subarray(Math.max(0, end - AVERAGE_ROWS), end);
  const sum = window.reduce((a, b) => a + b, 0);
  return window.length < AVERAGE_ROWS || Number.isNaN(sum) ? null : sum / AVERAGE_ROWS;
}

/** 由原始價欄取最後一個交易日的行情；沒有任何列時為 null。規則同後端 quotes 端點（樣本 contracts/fixtures/quotes/）。 */
export function quoteOf(columns: BarColumns, meta: QuoteMeta): Quote | null {
  const last = columns.n - 1;
  if (last < 0) return null;
  const price = (values: Int32Array, i: number): number | null =>
    values[i] === MISSING_PRICE ? null : (values[i] as number) / columns.priceScale;
  const amount = (values: Float64Array): number | null => {
    const value = values[last] as number;
    return Number.isNaN(value) ? null : value;
  };

  // 前一交易日沒有成交價時，往前找最後一個收盤
  let previous = last - 1;
  while (previous >= 0 && columns.close[previous] === MISSING_PRICE) previous--;

  const date = daysToIso(columns.date[last] as number);
  const close = price(columns.close, last);
  let base = previous < 0 ? null : price(columns.close, previous);
  let exDividend = false;
  if (previous >= 0) {
    const since = daysToIso(columns.date[previous] as number);
    // 上次收盤之後（含停牌期間）生效的最後一個事件
    const event = meta.adjust_events
      .filter((e) => e.ex_date > since && e.ex_date <= date)
      .sort((a, b) => a.ex_date.localeCompare(b.ex_date))
      .at(-1);
    if (event) {
      base = event.ref_price;
      exDividend = true;
    }
  }

  const change = close === null || base === null ? null : Math.round((close - base) * 10_000) / 10_000;
  return {
    date,
    open: price(columns.open, last),
    high: price(columns.high, last),
    low: price(columns.low, last),
    close,
    volumeShares: amount(columns.volumeShares),
    turnoverTwd: amount(columns.turnoverTwd),
    avgVolume30dShares: averageVolume(columns.volumeShares),
    base,
    change,
    changePct: change === null || base === null ? null : (change / base) * 100,
    direction: directionOf(change),
    exDividend,
  };
}

/** 該價位要顯示幾位小數：升降單位的位數，但不得把實際值（例如參考價）捨掉。 */
function decimals(price: number, rule: TickRule, date: string): number {
  const tick = tickSize(price, rule, date);
  const byTick = tick >= 1 ? 0 : tick >= 0.1 ? 1 : 2;
  let digits = byTick;
  while (digits < 2 && Math.abs(Number(price.toFixed(digits)) - price) > 1e-6) digits++;
  return digits;
}

const grouped = (text: string): string => {
  const [integer = "", fraction] = text.split(".");
  const head = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return fraction === undefined ? head : `${head}.${fraction}`;
};

export function formatPrice(price: number | null, rule: TickRule, date: string): string {
  return price === null || !Number.isFinite(price) ? MISSING : grouped(price.toFixed(decimals(price, rule, date)));
}

/** 漲跌值：帶正負號，小數位取兩個比較價中較細的一方。 */
export function formatSigned(value: number | null, rule: TickRule, date: string, prices: readonly (number | null)[]): string {
  if (value === null || !Number.isFinite(value)) return MISSING;
  const digits = Math.max(0, ...prices.map((p) => (p === null ? 0 : decimals(p, rule, date))));
  return `${value > 0 ? "+" : ""}${grouped(value.toFixed(digits))}`;
}

export const formatPercent = (value: number | null): string =>
  value === null || !Number.isFinite(value) ? MISSING : `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;

/** 固定小數位（指標值、復權後的價差）。 */
export const formatNumber = (value: number | null, digits: number, signed = false): string =>
  value === null || !Number.isFinite(value) ? MISSING : `${signed && value > 0 ? "+" : ""}${grouped(value.toFixed(digits))}`;

export const directionOf = (change: number | null): Direction => (change === null || change === 0 ? "flat" : change > 0 ? "up" : "down");

export function formatVolume(shares: number | null): string {
  if (shares === null || !Number.isFinite(shares)) return MISSING;
  return Math.abs(shares) < 1000 ? `${Math.round(shares)} 股` : `${thousands(shares / 1000)} 張`;
}
