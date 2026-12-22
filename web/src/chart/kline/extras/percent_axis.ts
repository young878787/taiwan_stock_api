/**
 * 百分比座標：0% 是畫面上看得到的最左一根。
 * 函式庫內建的百分比軸用可視範圍的第一根當基準，而那一根通常已在畫面左緣外，看得到的第一根因此不是 0%。
 */
import { registerYAxis, type Chart } from "klinecharts";

import { CANDLE } from "../host";

export const PERCENT_AXIS = "ks_percent";

/** 畫面左緣所在的那一根；左邊留白時是第一根。 */
export function firstVisible(chart: Chart): number {
  const { from } = chart.getVisibleRange();
  const [edge] = chart.convertFromPixel([{ x: 0 }], { paneId: CANDLE }) as { dataIndex?: number }[];
  return Math.max(from, edge?.dataIndex ?? from);
}

registerYAxis({
  name: PERCENT_AXIS,
  minSpan: () => 0.01,
  displayValueToText: (value) => `${value.toFixed(2)}%`,
  // 價格與百分比是線性關係：在目前的上下界之間內插
  valueToRealValue: (value, { range }) => (range.range === 0 ? range.realFrom : ((value - range.from) / range.range) * range.realRange + range.realFrom),
  realValueToValue: (value, { range }) => (range.realRange === 0 ? range.from : ((value - range.realFrom) / range.realRange) * range.range + range.from),
  createRange: ({ chart, defaultRange }) => {
    const base = chart.getDataList()[firstVisible(chart)]?.close;
    if (!base) return defaultRange;
    const percent = (price: number) => (price / base - 1) * 100;
    const [realFrom, realTo] = [percent(defaultRange.from), percent(defaultRange.to)];
    const realRange = realTo - realFrom;
    return { ...defaultRange, realFrom, realTo, realRange, displayFrom: realFrom, displayTo: realTo, displayRange: realRange };
  },
});
