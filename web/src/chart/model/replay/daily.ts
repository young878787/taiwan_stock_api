/** 日 K 原始價：部位走勢、漲跌停價、手繪位置用。重播中價格只給到重播日。 */
import type { BarColumns } from "../../../data";
import type { ChartBar } from "../../port";
import { buildBars, type SeriesOptions } from "../series";
import { createTimeline, type Timeline } from "../timeline";

export interface DailySeries {
  /** date＝重播日，null＝不在重播。時間軸（哪些日期有 K 棒）一律維持完整，後面的線才不會位移。 */
  at(date: string | null): { days: readonly ChartBar[]; timeline: Timeline };
}

function countUntil(bars: readonly ChartBar[], date: string): number {
  let low = 0;
  let high = bars.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if ((bars[mid] as ChartBar).date <= date) low = mid + 1;
    else high = mid;
  }
  return low;
}

export function createDailySeries(columns: BarColumns, meta: SeriesOptions): DailySeries {
  const all = buildBars(columns, meta, "none", "1d");
  const timeline = createTimeline(
    all.map((bar) => bar.date),
    "1d",
  );
  // 同一個重播日回傳同一個陣列：部位走勢以它判斷要不要重算
  let visible: { date: string; days: readonly ChartBar[] } | null = null;
  return {
    at(date) {
      if (date === null) return { days: all, timeline };
      if (visible?.date !== date) visible = { date, days: all.slice(0, countUntil(all, date)) };
      return { days: visible.days, timeline };
    },
  };
}
