/** 繪圖模型測試共用：手寫日 K 與固定的座標範圍。 */
import { createFrame, type AxisScale, type Frame } from "../../../../src/chart/model/drawing/geometry";
import type { ChartBar } from "../../../../src/chart/port";

/** [日期, 高, 低, 收]；開盤取收盤。 */
export type Day = [string, number, number, number];

export const days = (rows: readonly Day[]): ChartBar[] =>
  rows.map(([date, high, low, close]) => ({
    date,
    firstDate: date,
    open: close,
    high,
    low,
    close,
    volumeShares: 1000,
    turnoverTwd: close * 1000,
    provisional: false,
  }));

/** 1000×400，一根 10px，第 0 根在 x=5；價格 200（上）～100（下）。 */
export const frame = (scale: AxisScale = "linear"): Frame =>
  createFrame({ width: 1000, height: 400, barSpace: 10, origin: 5, top: 200, bottom: 100, scale });

/** 從 2026-06-01（一）起的平日。 */
export function weekdays(count: number, start = "2026-06-01"): string[] {
  const dates: string[] = [];
  for (let day = Date.parse(`${start}T00:00:00Z`); dates.length < count; day += 86_400_000) {
    const date = new Date(day);
    if (date.getUTCDay() % 6 !== 0) dates.push(date.toISOString().slice(0, 10));
  }
  return dates;
}
