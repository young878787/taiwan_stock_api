/**
 * 比較標的：以主標的的 K 棒為時間軸，值＝收盤÷基準日收盤−1，基準日＝畫面最左一根。
 * 比較標的當日沒有成交就沒有點；基準日沒有成交時取其前最近一個收盤。
 */
import { isoToDays } from "../../../data";
import type { AdjustView, ChartBar, DailyInterval, CompareSeries } from "../../port";
import { asOf } from "../replay/replay";
import { bucketKey } from "../resample";
import { buildBars } from "../series";

export interface AlignedCloses {
  /** 與主標的 K 棒等長；沒有成交＝NaN。 */
  close: Float64Array;
  /** 到這一根為止最近的收盤；還沒上市＝NaN。 */
  carried: Float64Array;
}

/** other 須與 bars 同週期、同復權。 */
export function alignCloses(bars: readonly ChartBar[], other: readonly ChartBar[], interval: DailyInterval): AlignedCloses {
  const keyOf = (bar: ChartBar) => bucketKey(isoToDays(bar.date), interval);
  const close = new Float64Array(bars.length).fill(NaN);
  const carried = new Float64Array(bars.length).fill(NaN);
  let at = 0;
  let last = NaN;
  bars.forEach((bar, i) => {
    const key = keyOf(bar);
    for (let next = other[at]; next && keyOf(next) <= key; next = other[++at]) {
      last = next.close;
      if (keyOf(next) === key) close[i] = next.close;
    }
    carried[i] = last;
  });
  return { close, carried };
}

export interface CompareContext {
  /** 主標的的 K 棒（重播中只到重播日）。 */
  bars: readonly ChartBar[];
  interval: DailyInterval;
  adjust: AdjustView;
  /** 重播日；之後的價格與除權息一律不得使用。 */
  asOf: string | null;
}

/** 比較標的用與主標的相同的復權與週期。 */
export function compareCloses(item: Pick<CompareSeries, "bars" | "meta">, { bars, interval, adjust, asOf: date }: CompareContext): AlignedCloses {
  const { columns, meta } = date === null ? { columns: item.bars, meta: item.meta } : asOf(item.bars, item.meta, date);
  return alignCloses(bars, buildBars(columns, meta, adjust, interval), interval);
}

export interface CompareBase {
  /** 基準收盤；畫面內外都沒有可用的收盤時為 NaN。 */
  price: number;
  /** 上市較晚：由第幾根起算；不是這種情況時為 null。 */
  since: number | null;
}

/** 畫面範圍 [from, to) 的基準。 */
export function compareBase({ close, carried }: AlignedCloses, from: number, to: number): CompareBase {
  const base = carried[from] ?? NaN;
  if (!Number.isNaN(base)) return { price: base, since: null };
  for (let i = from; i < Math.min(to, close.length); i++) {
    const price = close[i] as number;
    if (!Number.isNaN(price)) return { price, since: i };
  }
  return { price: NaN, since: null };
}

/** 漲跌幅（比例，0.1＝+10%）；沒有成交或沒有基準時為 null。 */
export function compareChange({ close }: AlignedCloses, base: CompareBase, index: number): number | null {
  const change = (close[index] ?? NaN) / base.price - 1;
  return Number.isNaN(change) ? null : change;
}
