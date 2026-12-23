/**
 * K 棒重播（計畫書 §1.6）：T＝重播日，K 棒、復權與行情只由 T（含）以前的日K 與除權息事件算出。
 *
 * - 週、月 K 由截斷後的日K 重採樣，T 所在的那根是未完成的 K 棒。
 * - T 之後唯一用到的是「哪些日期有 K 棒」：時間軸維持完整，畫到未來的線在 K 棒出現後不會位移。
 * - 前進時只重算 T 所在的那一根起的部分，結果與從頭重建逐值相同；
 *   前復權跨過除權息日時歷史價格全變，才整批重建。
 */
import { daysToIso, isoToDays, MISSING_PRICE, type AdjustEvent, type BarColumns } from "../../../data";
import type { AdjustView, ChartBar, DailyInterval, ReplayState } from "../../port";
import { bucketKey } from "../resample";
import { barTimestamp, buildBars, type SeriesOptions } from "../series";
import { createTimeline, type Timeline } from "../timeline";

export interface ReplaySource {
  columns: BarColumns;
  meta: SeriesOptions;
  interval: DailyInterval;
  adjust: AdjustView;
}

/** append：from 起的 K 棒是新增的（第一根可能是更新原本未完成的那根）；reload：整批都變了。 */
export type ReplayMove = { kind: "append"; from: number } | { kind: "reload" };

export interface Replay {
  readonly state: ReplayState;
  readonly bars: readonly ChartBar[];
  readonly timeline: Timeline;
  /** T（含）以前的除權息事件。 */
  readonly events: readonly AdjustEvent[];
  /** 第幾根的日期；未完成的週、月 K 也給走完後的日期（只用來定位手繪點）。 */
  axisDateAt(index: number): string;
  /** 第幾根的圖表時間戳：未完成的週、月 K 沿用該桶完成後的時間戳，更新時才是同一根。 */
  timestampAt(index: number): number;
  /** 走幾根（負＝後退）；走不動時為 null。 */
  step(count: number): ReplayMove | null;
}

function sliceRows(columns: BarColumns, from: number, to: number): BarColumns {
  return {
    n: to - from,
    priceScale: columns.priceScale,
    date: columns.date.subarray(from, to),
    open: columns.open.subarray(from, to),
    high: columns.high.subarray(from, to),
    low: columns.low.subarray(from, to),
    close: columns.close.subarray(from, to),
    volumeShares: columns.volumeShares.subarray(from, to),
    turnoverTwd: columns.turnoverTwd.subarray(from, to),
  };
}

/** 日期（日數）早於 day 的列數。 */
function rowsBefore(dates: Int32Array, day: number): number {
  let low = 0;
  let high = dates.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if ((dates[mid] as number) < day) low = mid + 1;
    else high = mid;
  }
  return low;
}

/** 某一天收盤當時看得到的資料：之後的日K、除權息事件與暫值標示都不存在。 */
export function asOf<M extends SeriesOptions>(columns: BarColumns, meta: M, date: string): { columns: BarColumns; meta: M } {
  const provisional = meta.provisional_volume_date;
  return {
    columns: sliceRows(columns, 0, rowsBefore(columns.date, isoToDays(date) + 1)),
    meta: {
      ...meta,
      adjust_events: meta.adjust_events.filter((e) => e.ex_date <= date),
      provisional_volume_date: provisional !== null && provisional <= date ? provisional : null,
    },
  };
}

const hasPrice = (c: BarColumns, i: number): boolean =>
  c.open[i] !== MISSING_PRICE && c.high[i] !== MISSING_PRICE && c.low[i] !== MISSING_PRICE && c.close[i] !== MISSING_PRICE;

/** 已出現的 K 棒用它自己的日期，之後的格子用完整序列的交易日。 */
function replayTimeline(axis: readonly string[], base: Timeline, bars: readonly ChartBar[], interval: DailyInterval): Timeline {
  const last = bars.length - 1;
  const lastTimestamp = barTimestamp(axis[last] as string);
  const dateAt = (index: number) => (index === last ? (bars[last] as ChartBar).date : base.dateAt(index));
  return {
    length: bars.length,
    indexOf: base.indexOf,
    dateAt,
    dateOfTimestamp(timestamp) {
      if (timestamp < lastTimestamp) return base.dateOfTimestamp(timestamp);
      // 函式庫由最後一根往後外插時間戳，不能拿去對完整序列的時間戳（週五＋3 天會誤認成下一根）
      return dateAt(last + periodsBetween(lastTimestamp, timestamp, interval));
    },
  };
}

function periodsBetween(from: number, to: number, interval: DailyInterval): number {
  if (interval !== "1mo") return Math.round((to - from) / (86_400_000 * (interval === "1w" ? 7 : 1)));
  const month = (timestamp: number) => new Date(timestamp).getUTCFullYear() * 12 + new Date(timestamp).getUTCMonth();
  return month(to) - month(from);
}

/** date 不是交易日時取前一個交易日，超出範圍夾到頭尾；沒有任何 K 棒時為 null。 */
export function createReplay({ columns, meta, interval, adjust }: ReplaySource, date: string): Replay | null {
  let firstRow = 0;
  while (firstRow < columns.n && !hasPrice(columns, firstRow)) firstRow++;
  if (firstRow === columns.n) return null;

  const axis = buildBars(columns, meta, "none", interval).map((bar) => bar.date);
  const base = createTimeline(axis, interval);
  const lastIndex = axis.length - 1;

  const row = Math.max(firstRow, rowsBefore(columns.date, isoToDays(date) + 1) - 1);
  let current = daysToIso(columns.date[row] as number);
  let visible = asOf(columns, meta, current);
  let bars: readonly ChartBar[] = buildBars(visible.columns, visible.meta, adjust, interval);
  let timeline = replayTimeline(axis, base, bars, interval);

  const target = (count: number): string | null => {
    const at = bars.length - 1;
    if (count < 0) {
      const previous = axis[Math.max(0, at + count)] as string;
      return previous < current ? previous : null;
    }
    // 目前這根還沒走完時，第一步是把它走完
    const completed = (axis[at] as string) <= current ? at : at - 1;
    const next = axis[Math.min(lastIndex, completed + count)] as string;
    return next > current ? next : null;
  };

  const moveTo = (next: string): ReplayMove => {
    const previous = current;
    const before = visible.meta.adjust_events.length;
    current = next;
    visible = asOf(columns, meta, next);
    const repriced = adjust === "forward" && visible.meta.adjust_events.length !== before;
    if (next < previous || repriced) {
      bars = buildBars(visible.columns, visible.meta, adjust, interval);
      timeline = replayTimeline(axis, base, bars, interval);
      return { kind: "reload" };
    }
    // 從前一個重播日所在的那一桶開始重算
    const { columns: rows } = visible;
    const day = isoToDays(previous);
    let start = rowsBefore(rows.date, day + 1);
    if (interval !== "1d") {
      const key = bucketKey(day, interval);
      while (start > 0 && bucketKey(rows.date[start - 1] as number, interval) === key) start--;
    }
    const tail = buildBars(sliceRows(rows, start, rows.n), visible.meta, adjust, interval);
    const from = daysToIso(rows.date[start] as number);
    const kept = (bars.at(-1) as ChartBar).firstDate >= from ? bars.length - 1 : bars.length;
    bars = [...bars.slice(0, kept), ...tail];
    timeline = replayTimeline(axis, base, bars, interval);
    return { kind: "append", from: kept };
  };

  return {
    get state() {
      return { date: current, atEnd: bars.length - 1 === lastIndex && (axis[lastIndex] as string) <= current };
    },
    get bars() {
      return bars;
    },
    get timeline() {
      return timeline;
    },
    get events() {
      return visible.meta.adjust_events;
    },
    axisDateAt: base.dateAt,
    timestampAt: (index) => barTimestamp(axis[index] as string),
    step(count) {
      const next = target(count);
      return next === null ? null : moveTo(next);
    },
  };
}
