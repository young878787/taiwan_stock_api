/**
 * 時間鍵 ↔ 第幾根 K 棒。序列範圍外（停牌缺口以外的過去與未來）以平日外插，
 * 線條因此能延伸到最後一根之後，也能畫在尚未載入的歷史上。
 *
 * 不含休市日曆：未來的農曆年假等仍占一格，只影響未來區段的水平位置。
 */
import { daysToIso, isoToDays } from "../../data";
import type { ChartInterval } from "../port";
import { dayOf, isIntraday, slotKey, slotOf, stepMinutes, type IntradayInterval } from "./intraday";
import { bucketKey } from "./resample";
import { barTimestamp } from "./series";

export interface Timeline {
  readonly length: number;
  /**
   * 時間鍵所在的 K 棒；該桶沒有 K 棒時取前一根；超出序列時為外插位置（可為負）。
   * 分K 圖上沒有時刻的日期是當日第一根。
   */
  indexOf(iso: string): number;
  /** 第幾根的時間鍵；超出序列時為該外插桶的代表日（日＝該平日，週＝週五，月＝最後平日）。 */
  dateAt(index: number): string;
  /** 圖表函式庫的時間戳（範圍外是它自己外插的值）→ 同一套日期。 */
  dateOfTimestamp(timestamp: number): string;
}

const DAY_MS = 86_400_000;

/** 1970-01-01 是星期四。 */
const isWeekend = (days: number): boolean => ((((days + 4) % 7) + 7) % 7) % 6 === 0;

/** 從 days 往 step 方向走 count 個平日。 */
function walkWeekdays(days: number, count: number, step: 1 | -1): number {
  let current = days;
  for (let left = count; left > 0; ) {
    current += step;
    if (!isWeekend(current)) left--;
  }
  return current;
}

/** (from, to] 之間的平日數。 */
function weekdaysBetween(from: number, to: number): number {
  let count = 0;
  for (let d = from + 1; d <= to; d++) if (!isWeekend(d)) count++;
  return count;
}

/** 桶鍵 → 代表日。 */
function bucketDay(key: number, interval: "1w" | "1mo"): number {
  // 週鍵 k 的週一是 7k−3，週五是 7k+1
  if (interval === "1w") return key * 7 + 1;
  let last = Date.UTC(Math.floor(key / 12), (((key % 12) + 12) % 12) + 1, 0) / DAY_MS;
  while (isWeekend(last)) last--;
  return last;
}

const monthKey = (timestamp: number): number => {
  const date = new Date(timestamp);
  return date.getUTCFullYear() * 12 + date.getUTCMonth();
};

/** 分K：以每個平日固定格數外插；沒收錄的日子不占位置。 */
function createIntradayTimeline(keys: readonly string[], interval: IntradayInterval): Timeline {
  const slots = keys.map((key) => slotOf(key, interval));
  const { length } = keys;
  const lastIndex = length - 1;
  const byTimestamp = new Map(keys.map((key) => [barTimestamp(key), key]));

  const indexOf = (key: string): number => {
    if (length === 0) return 0;
    const slot = slotOf(key, interval);
    const [first, last] = [slots[0] as number, slots[lastIndex] as number];
    if (slot > last) return lastIndex + slot - last;
    if (slot < first) return slot - first;
    let low = 0;
    let high = length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if ((slots[mid] as number) <= slot) low = mid + 1;
      else high = mid;
    }
    // 當天開頭缺漏：取當天第一根，不要落到前一天
    const [found, next] = [keys[low - 1] as string, keys[low]];
    return next !== undefined && dayOf(found) !== dayOf(key) && dayOf(next) === dayOf(key) ? low : low - 1;
  };

  const dateAt = (index: number): string => {
    if (length === 0) throw new Error("沒有 K 棒，無法換算時間");
    if (index >= 0 && index <= lastIndex) return keys[index] as string;
    const anchor = index > lastIndex ? lastIndex : 0;
    return slotKey((slots[anchor] as number) + index - anchor, interval);
  };

  const dateOfTimestamp = (timestamp: number): string => {
    const exact = byTimestamp.get(timestamp);
    if (exact !== undefined) return exact;
    if (length === 0) return new Date(timestamp).toISOString().slice(0, 16);
    const last = barTimestamp(keys[lastIndex] as string);
    const [anchor, from] = timestamp > last ? [lastIndex, last] : [0, barTimestamp(keys[0] as string)];
    return dateAt(anchor + Math.round((timestamp - from) / (stepMinutes(interval) * 60_000)));
  };

  return { length, indexOf, dateAt, dateOfTimestamp };
}

export function createTimeline(dates: readonly string[], interval: ChartInterval): Timeline {
  if (isIntraday(interval)) return createIntradayTimeline(dates, interval);
  const days = dates.map(isoToDays);
  const keys = days.map((d) => bucketKey(d, interval));
  const length = dates.length;
  const lastIndex = length - 1;
  const byTimestamp = new Map(dates.map((iso) => [barTimestamp(iso), iso]));

  const indexOf = (iso: string): number => {
    if (length === 0) return 0;
    const day = isoToDays(iso);
    const key = bucketKey(day, interval);
    const firstKey = keys[0] as number;
    const lastKey = keys[lastIndex] as number;
    if (key > lastKey) {
      return lastIndex + (interval === "1d" ? Math.max(1, weekdaysBetween(days[lastIndex] as number, day)) : key - lastKey);
    }
    if (key < firstKey) {
      return interval === "1d" ? -Math.max(1, weekdaysBetween(day - 1, (days[0] as number) - 1)) : key - firstKey;
    }
    // 最後一個鍵 ≤ key 的位置
    let low = 0;
    let high = length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if ((keys[mid] as number) <= key) low = mid + 1;
      else high = mid;
    }
    return low - 1;
  };

  const dateAt = (index: number): string => {
    if (length === 0) throw new Error("沒有 K 棒，無法換算日期");
    if (index >= 0 && index <= lastIndex) return dates[index] as string;
    const beyond = index > lastIndex;
    const anchor = beyond ? lastIndex : 0;
    const offset = index - anchor;
    if (interval === "1d") return daysToIso(walkWeekdays(days[anchor] as number, Math.abs(offset), beyond ? 1 : -1));
    return daysToIso(bucketDay((keys[anchor] as number) + offset, interval));
  };

  const dateOfTimestamp = (timestamp: number): string => {
    const exact = byTimestamp.get(timestamp);
    if (exact !== undefined) return exact;
    if (length === 0) return new Date(timestamp).toISOString().slice(0, 10);
    const anchor = timestamp > barTimestamp(dates[lastIndex] as string) ? lastIndex : 0;
    const from = barTimestamp(dates[anchor] as string);
    const offset =
      interval === "1mo"
        ? monthKey(timestamp) - monthKey(from)
        : Math.round((timestamp - from) / (DAY_MS * (interval === "1w" ? 7 : 1)));
    return dateAt(anchor + offset);
  };

  return { length, indexOf, dateAt, dateOfTimestamp };
}
