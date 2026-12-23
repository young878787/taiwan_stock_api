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
