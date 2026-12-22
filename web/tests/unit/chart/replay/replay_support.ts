/** 重播測試共用：固定種子的日K（含停牌缺值、除權息、暫值量）與「畫面上看得到的全部輸出」。 */
import type { SeriesMeta, AdjustView, ChartInterval, ChartMarker } from "../../../../src/chart/port";
import { barChange } from "../../../../src/chart/model/change";
import { indicatorRows } from "../../../../src/chart/model/indicator_rows";
import { placeMarkers } from "../../../../src/chart/model/markers";
import { limitPrices } from "../../../../src/chart/model/drawing/limits";
import { positionOutcome } from "../../../../src/chart/model/drawing/outcome";
import { createDailySeries } from "../../../../src/chart/model/replay/daily";
import { asOf, createReplay, type Replay, type ReplaySource } from "../../../../src/chart/model/replay/replay";
import { daysToIso, isoToDays, MISSING_PRICE, type BarColumns } from "../../../../src/data";
import { quoteOf } from "../../../../src/ui/format/quote";

export const INTERVALS: ChartInterval[] = ["1d", "1w", "1mo"];
export const ADJUSTS: AdjustView[] = ["none", "forward"];
export const INDICATORS = ["sma", "ema", "boll", "macd", "rsi", "kd", "vol_ma"];

export function seeded(seed: number): () => number {
  let state = seed;
  return () => (state = (state * 48271) % 2147483647) / 2147483647;
}

type Meta = SeriesMeta & { tick_rule: "stock" };

export interface Daily {
  columns: BarColumns;
  meta: Meta;
}

/** 平日序列；約 4% 休市、4% 停牌（有列無價）；最後一天的量是暫值。 */
export function daily(seed: number, count: number, start = "2025-01-02"): Daily {
  const random = seeded(seed);
  const dates: number[] = [];
  for (let day = isoToDays(start); dates.length < count; day++) {
    const weekday = new Date(day * 86_400_000).getUTCDay();
    if (weekday !== 0 && weekday !== 6 && random() > 0.04) dates.push(day);
  }
  const columns: BarColumns = {
    n: count,
    priceScale: 100,
    date: Int32Array.from(dates),
    open: new Int32Array(count),
    high: new Int32Array(count),
    low: new Int32Array(count),
    close: new Int32Array(count),
    volumeShares: new Float64Array(count),
    turnoverTwd: new Float64Array(count),
  };
  const events: Meta["adjust_events"] = [];
  let close = 10_000;
  for (let i = 0; i < count; i++) {
    if (i > 5 && random() < 0.03) {
      const reference = Math.round(close * (0.9 + random() * 0.08));
      events.push({ ex_date: daysToIso(dates[i] as number), prev_close: close / 100, ref_price: reference / 100, kind: "cash_dividend" } as Meta["adjust_events"][number]);
      close = reference;
    }
    fillRow(columns, i, close, random);
    if (i > 0 && random() < 0.04) for (const key of ["open", "high", "low", "close"] as const) columns[key][i] = MISSING_PRICE;
    else close = columns.close[i] as number;
  }
  return {
    columns,
    meta: { symbol: "2330", tick_rule: "stock", adjust_events: events, provisional_volume_date: daysToIso(dates[count - 1] as number) },
  };
}

function fillRow(columns: BarColumns, i: number, previous: number, random: () => number): void {
  const open = Math.round(previous * (0.98 + random() * 0.04));
  const close = Math.max(500, Math.round(open * (0.96 + random() * 0.08)));
  columns.open[i] = open;
  columns.close[i] = close;
  columns.high[i] = Math.max(open, close) + Math.round(random() * 50);
  columns.low[i] = Math.min(open, close) - Math.round(random() * 50);
  columns.volumeShares[i] = Math.round(random() * 1e7);
  columns.turnoverTwd[i] = Math.round(random() * 1e9);
}

/** 改掉 date 之後的每一個價量與除權息事件（交易日不變），之前的一個都不動。 */
export function rewriteFuture({ columns, meta }: Daily, date: string, seed: number): Daily {
  const random = seeded(seed);
  const next = structuredClone(columns);
  const events = meta.adjust_events.filter((e) => e.ex_date <= date);
  for (let i = 0; i < next.n; i++) {
    const iso = daysToIso(next.date[i] as number);
    if (iso <= date) continue;
    if (next.close[i] !== MISSING_PRICE) fillRow(next, i, 3_000 + Math.round(random() * 90_000), random);
    else next.volumeShares[i] = Math.round(random() * 1e7);
    if (random() < 0.1) events.push({ ...(meta.adjust_events[0] as Meta["adjust_events"][number]), ex_date: iso, prev_close: 100, ref_price: 40 + random() * 50 });
  }
  return { columns: next, meta: { ...meta, adjust_events: events } };
}

export const tradedDates = ({ columns }: Daily): string[] =>
  Array.from(columns.date, daysToIso).filter((_, i) => columns.close[i] !== MISSING_PRICE);

export const sourceOf = (data: Daily, interval: ChartInterval, adjust: AdjustView): ReplaySource => ({ ...data, interval, adjust });

export function replayAt(data: Daily, date: string, interval: ChartInterval, adjust: AdjustView): Replay {
  const replay = createReplay(sourceOf(data, interval, adjust), date);
  if (!replay) throw new Error("沒有可重播的 K 棒");
  return replay;
}

/** 重播畫面上由資料算出來的全部輸出。 */
export function output(data: Daily, replay: Replay, interval: ChartInterval, adjust: AdjustView, markers: readonly ChartMarker[] = []) {
  const { bars, events, timeline, state } = replay;
  const last = bars.length - 1;
  const rows = bars.map((b) => ({ ...b, volume: b.volumeShares }));
  const past = asOf(data.columns, data.meta, state.date);
  // 畫在圖上的部位與漲跌停價用的是日 K，右緣刻意拉到重播日之後
  const { days, timeline: dayAxis } = createDailySeries(data.columns, data.meta).at(state.date);
  const entry = days.at(-6);
  const position = entry && { entry: entry.close, entryDate: entry.date, endDate: "9999-12-31" };
  return {
    state,
    bars,
    outcomes: position && [
      positionOutcome({ ...position, side: "long", target: entry.close * 1.3, stop: entry.close * 0.7 }, days, events),
      positionOutcome({ ...position, side: "short", target: entry.close * 0.7, stop: entry.close * 1.3 }, days, events),
    ],
    limits: [state.date, dayAxis.dateAt(days.length), dayAxis.dateAt(days.length + 1)].map((date) => limitPrices(date, days, dayAxis, events)),
    indicators: INDICATORS.map((id) => indicatorRows(id, {}, rows)),
    latest: barChange(bars, last, adjust, events),
    quote: quoteOf(past.columns, past.meta),
    markers: placeMarkers(markers, { timeline, interval, adjust, events, tickRule: "stock" }, bars),
    axis: Array.from({ length: 40 }, (_, i) => timeline.dateAt(last - 10 + i)),
  };
}
