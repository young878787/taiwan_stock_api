/**
 * K 棒的時間鍵與分K 的時段。
 *
 * 時間鍵：日、週、月 K 是交易日 `YYYY-MM-DD`；分K 再加上開始時刻 `YYYY-MM-DDTHH:MM`（台北）。
 * 鍵可以直接用字串比大小，沒有時刻的視為當日 00:00；只要日期的地方用 `dayOf` 取。
 *
 * 一天 09:00～13:30 共 270 分鐘；13:30 的收盤撮合併入最後一根，所以 15 分K 一天 18 根、
 * 1 小時 5 根（整點起算）、4 小時 2 根（09:00–13:00、13:00–13:30）。
 */
import { daysToIso, isoToDays, type DrawingPoint } from "../../data";
import type { ChartInterval, DailyInterval } from "../port";

export type IntradayInterval = Extract<ChartInterval, "15m" | "1h" | "4h">;

const STEP: Record<IntradayInterval, number> = { "15m": 15, "1h": 60, "4h": 240 };
const OPEN = 9 * 60;
export const SESSION_MIN = 270;

export const isIntraday = (interval: ChartInterval): interval is IntradayInterval => interval in STEP;
/** 只認得日頻的計算（籌碼、比較、跳到日期）在分K 上以日 K 看待。 */
export const asDaily = (interval: ChartInterval): DailyInterval => (isIntraday(interval) ? "1d" : interval);
export const stepMinutes = (interval: IntradayInterval): number => STEP[interval];

export const dayOf = (key: string): string => key.slice(0, 10);
/** 時間鍵 → 當日時刻；日 K 的鍵沒有時刻。 */
export const clockOf = (key: string): string | null => (key.length > 10 ? key.slice(11) : null);
/** 給人看的寫法。 */
export const timeText = (key: string): string => key.replace("T", " ");

/** 線條錨點 → 時間鍵。日、週、月圖只看日期。 */
export const pointKey = ({ time, clock }: Pick<DrawingPoint, "time" | "clock">, interval: ChartInterval): string =>
  clock !== undefined && isIntraday(interval) ? `${time}T${clock}` : time;
/** 時間鍵 → 線條錨點的日期與時刻。 */
export const pointTime = (key: string): Pick<DrawingPoint, "time" | "clock"> => {
  const clock = clockOf(key);
  return { time: dayOf(key), ...(clock !== null && { clock }) };
};

/** 開盤後第幾分鐘 → 時間鍵。 */
export const sessionKey = (day: string, minute: number): string => {
  const total = OPEN + minute;
  const two = (value: number) => String(Math.floor(value)).padStart(2, "0");
  return `${day}T${two(total / 60)}:${two(total % 60)}`;
};
/** 時間鍵 → 開盤後第幾分鐘；沒有時刻視為開盤，時段外夾到頭尾。 */
export const sessionMinute = (key: string): number => {
  const clock = clockOf(key);
  if (clock === null) return 0;
  const minute = Number(clock.slice(0, 2)) * 60 + Number(clock.slice(3)) - OPEN;
  return Math.min(SESSION_MIN - 1, Math.max(0, minute));
};
/** 那一分鐘所在的 K 棒是開盤後第幾分鐘開始的。 */
export const barMinute = (minute: number, interval: IntradayInterval): number => minute - (minute % STEP[interval]);

const slotsPerDay = (interval: IntradayInterval): number => Math.ceil(SESSION_MIN / STEP[interval]);

/**
 * 切換週期時對齊右緣：原本那根涵蓋的最後一段時間，在新週期的時間鍵。
 * minutes＝原本一根幾分鐘；日、週、月 K 給 SESSION_MIN（當天最後一根）。
 */
export const lastKeyOf = (key: string, minutes: number, interval: ChartInterval): string =>
  isIntraday(interval) ? sessionKey(dayOf(key), barMinute(Math.min(SESSION_MIN, sessionMinute(key) + minutes) - 1, interval)) : dayOf(key);

/** 第幾格：每個平日固定格數，隨時間遞增；週末併入星期五。1970-01-05 是星期一。 */
export function slotOf(key: string, interval: IntradayInterval): number {
  const days = isoToDays(key) - 4;
  const week = Math.floor(days / 7);
  const weekday = week * 5 + Math.min(4, days - week * 7);
  return weekday * slotsPerDay(interval) + Math.floor(sessionMinute(key) / STEP[interval]);
}

/** 第幾格 → 時間鍵。 */
export function slotKey(slot: number, interval: IntradayInterval): string {
  const size = slotsPerDay(interval);
  const weekday = Math.floor(slot / size);
  const week = Math.floor(weekday / 5);
  return sessionKey(daysToIso(week * 7 + (weekday - week * 5) + 4), (slot - weekday * size) * STEP[interval]);
}
