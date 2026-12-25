/** 進出場標記：交易日＋原始價 → 畫面上的位置（依目前的週期與復權模式）。 */
import type { ChartBar, ChartMarker } from "../port";
import { dayOf } from "./intraday";
import { toDisplay, type AnchorContext } from "./drawing/drawings";

export interface PlacedMarker {
  marker: ChartMarker;
  dataIndex: number;
  /** 成交價（目前復權模式下）。 */
  value: number;
  /** 圖示的位置：買點在該根最低價（往下畫）、賣點在最高價（往上畫），才不會疊在 K 棒上。 */
  anchor: number;
}

/** 估計文字寬度（12px 字）：全形字一格 12px，其餘 7px。 */
const textWidth = (text: string): number => [...text].reduce((sum, char) => sum + (char.charCodeAt(0) > 0x2e7f ? 12 : 7), 6);

/**
 * 每個標記和同一側（買在下、賣在上）最近的標記相距幾根；沒有鄰居時為 Infinity。
 * 縮小時標記會擠在一起，依這個距離決定文字寫多少。
 */
export function markerGaps(placed: readonly PlacedMarker[]): number[] {
  const gaps = placed.map(() => Infinity);
  for (const kind of ["entry", "exit"] as const) {
    const order = placed.flatMap(({ marker }, i) => (marker.kind === kind ? [i] : []));
    order.sort((a, b) => (placed[a] as PlacedMarker).dataIndex - (placed[b] as PlacedMarker).dataIndex);
    order.forEach((i, at) => {
      const next = order[at + 1];
      if (next === undefined) return;
      const gap = (placed[next] as PlacedMarker).dataIndex - (placed[i] as PlacedMarker).dataIndex;
      gaps[i] = Math.min(gaps[i] as number, gap);
      gaps[next] = gap;
    });
  }
  return gaps;
}

/** 這麼寬的空間寫得下什麼：完整說明、一個字，或只留三角形。 */
export function markerText({ kind, label }: ChartMarker, room: number): string {
  const short = kind === "entry" ? "買" : "賣";
  if (label && textWidth(label) <= room) return label;
  return textWidth(short) <= room ? short : "";
}

/** 落在目前序列範圍外的標記不畫（不外插位置，避免指到不存在的 K 棒）。 */
export function placeMarkers(
  markers: readonly ChartMarker[],
  ctx: AnchorContext,
  bars: readonly ChartBar[],
): PlacedMarker[] {
  const [oldest, latest] = [bars[0], bars.at(-1)];
  if (!oldest || !latest) return [];
  const [first, last] = [dayOf(oldest.firstDate), dayOf(latest.date)];
  return markers
    .filter((marker) => marker.date >= first && marker.date <= last)
    .map((marker) => {
      const [point] = toDisplay([{ time: marker.date, price_raw: marker.priceRaw }], ctx);
      const { dataIndex, value } = point as { dataIndex: number; value: number };
      const bar = bars[dataIndex] as ChartBar;
      return { marker, dataIndex, value, anchor: marker.kind === "entry" ? bar.low : bar.high };
    });
}
