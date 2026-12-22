/** 量尺：兩點間的價差、漲跌幅、K 棒數、日曆天數與區間成交量。 */
import { isoToDays, type AdjustEvent, type DrawingPoint } from "../../../data";
import type { AdjustView, ChartBar } from "../../port";
import type { DisplayPoint } from "./drawings";
import { thousands } from "./position";

export interface MeasureStats {
  /** 以畫面上的價格計（前復權檢視即含息）。 */
  change: number;
  changePct: number;
  bars: number;
  days: number;
  /** 兩端（含）之間的成交量（股）；沒有 K 棒或有缺值時為 null。 */
  volumeShares: number | null;
  provisional: boolean;
  /** 原始價檢視下區間跨越除權息日：價差不含股息。 */
  excludesDividend: boolean;
}

export function measureStats(
  points: readonly [DrawingPoint, DrawingPoint],
  placed: readonly [DisplayPoint, DisplayPoint],
  bars: readonly ChartBar[],
  adjust: AdjustView,
  events: readonly AdjustEvent[],
): MeasureStats {
  const [from, to] = placed;
  const span = bars.slice(Math.max(0, Math.min(from.dataIndex, to.dataIndex)), Math.max(0, Math.max(from.dataIndex, to.dataIndex) + 1));
  const volume = span.reduce((sum, bar) => sum + bar.volumeShares, 0);
  const [start, end] = [points[0].time, points[1].time].sort() as [string, string];
  return {
    change: to.value - from.value,
    changePct: (to.value / from.value - 1) * 100,
    bars: to.dataIndex - from.dataIndex,
    days: isoToDays(points[1].time) - isoToDays(points[0].time),
    volumeShares: span.length > 0 && Number.isFinite(volume) ? volume : null,
    provisional: span.some((bar) => bar.provisional),
    excludesDividend: adjust === "none" && events.some((e) => e.ex_date > start && e.ex_date <= end),
  };
}

const signed = (value: number, digits: number): string => `${value > 0 ? "+" : ""}${value.toFixed(digits)}`;

export function measureLabels(s: MeasureStats): string[] {
  const volume = s.volumeShares === null ? "—" : `${thousands(s.volumeShares / 1000)} 張${s.provisional ? "（暫）" : ""}`;
  return [
    `${signed(s.change, 2)}（${signed(s.changePct, 2)}%）${s.excludesDividend ? "未含息" : ""}`,
    `${s.bars} 根，${s.days} 天`,
    `量 ${volume}`,
  ];
}
