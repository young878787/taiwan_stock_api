/** 垂直方向：價格軸的自動縮放與反轉。 */
import type { AxisGap, YAxis } from "klinecharts";

import { CANDLE, type ChartHost } from "../host";

/**
 * 函式庫的軸物件帶有「是否自動」的旗標，但不在公開型別裡（10.1.1 實測：拖價格軸後為 false，
 * 雙擊價格軸、換標的、overrideYAxis 後為 true）。升級後若拿不到就回報 null，畫面改用不顯示狀態的按鈕。
 */
const readAuto = (axis: YAxis | undefined): boolean | null =>
  (axis as { getAutoCalcTickFlag?: () => boolean } | undefined)?.getAutoCalcTickFlag?.() ?? null;

type Gap = Required<AxisGap>;
const swap = ({ top, bottom }: Gap): Gap => ({ top: bottom, bottom: top });
const same = (a: Gap | null, b: Gap): boolean => a !== null && a.top === b.top && a.bottom === b.bottom;

export interface PriceAxis {
  /** 主圖價格軸是否自動縮放；無法得知時為 null。 */
  isAuto(): boolean | null;
  /** all＝連同各副圖的軸。 */
  setAuto(all?: boolean): void;
  setInvert(on: boolean): void;
  /** 軸重建或留白改變後重新套用反轉。 */
  apply(): void;
}

export function createPriceAxis(host: ChartHost): PriceAxis {
  let invert = false;
  /** 反轉時寫進軸裡的留白；讀回來一樣就代表沒有別人改過它。 */
  let flipped: Gap | null = null;

  const axes = (paneId?: string): YAxis[] => host.view()?.chart.getYAxes(paneId === undefined ? {} : { paneId }) ?? [];
  const main = (): YAxis | undefined => axes(CANDLE)[0];

  const apply = (): void => {
    const chart = host.view()?.chart;
    const axis = main();
    if (!chart || !axis) return;
    const read: Gap = { top: 0, bottom: 0, ...axis.gap };
    // 留白以價格高低定義：反轉後要上下對調，成交量才仍有自己的空間
    const natural = same(flipped, read) ? swap(read) : read;
    const gap = invert ? swap(natural) : natural;
    flipped = invert ? gap : null;
    if (axis.reverse === invert && same(gap, read)) return;
    chart.overrideYAxis({ paneId: CANDLE, id: axis.id, name: axis.name, reverse: invert, gap });
  };

  return {
    isAuto: () => readAuto(main()),
    setAuto(all = false) {
      const chart = host.view()?.chart;
      // 覆寫任何欄位都會讓軸回到自動
      for (const axis of all ? axes() : axes(CANDLE).slice(0, 1)) {
        if (readAuto(axis) !== true) chart?.overrideYAxis({ paneId: axis.paneId, id: axis.id, name: axis.name });
      }
    },
    setInvert(on) {
      invert = on;
      apply();
    },
    apply,
  };
}
