/** 進出場標記：交易日＋原始價 → 畫面上的位置（依目前的週期與復權模式）。 */
import type { ChartBar, ChartMarker } from "../port";
import { toDisplay, type AnchorContext } from "./drawings";

export interface PlacedMarker {
  marker: ChartMarker;
  dataIndex: number;
  value: number;
}

/** 落在目前序列範圍外的標記不畫（不外插位置，避免指到不存在的 K 棒）。 */
export function placeMarkers(
  markers: readonly ChartMarker[],
  ctx: AnchorContext,
  bars: readonly ChartBar[],
): PlacedMarker[] {
  const first = bars[0]?.firstDate;
  const last = bars[bars.length - 1]?.date;
  if (first === undefined || last === undefined) return [];
  return markers
    .filter((marker) => marker.date >= first && marker.date <= last)
    .map((marker) => {
      const [point] = toDisplay([{ time: marker.date, price_raw: marker.priceRaw }], ctx);
      return { marker, ...(point as { dataIndex: number; value: number }) };
    });
}
