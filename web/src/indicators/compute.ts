/** 指標計算入口：驗證參數與輸入後分派到 `kernels`。 */

import { specOf, validateParams } from "./catalog";
import * as kernels from "./kernels";
import * as extra from "./kernels_extra";
import {
  type IndicatorBars,
  IndicatorInputError,
  type IndicatorOutputs,
  type IndicatorParams,
} from "./types";

/** 取出欄位並檢查每個值都是有限數值（null 轉進 TypedArray 會變 0，必須在轉換前擋下）。 */
function readColumn(bars: IndicatorBars, column: keyof IndicatorBars): Float64Array {
  const source = bars[column];
  if (source === undefined) throw new IndicatorInputError(column, null, `缺少欄位 ${column}`);
  const out = new Float64Array(source.length);
  for (let i = 0; i < source.length; i++) {
    const value = source[i];
    if (!Number.isFinite(value)) {
      throw new IndicatorInputError(column, i, `${column}[${i}] 為缺值或非有限值；指標輸入不得含 null／NaN`);
    }
    out[i] = value as number;
  }
  return out;
}

type Kernel = (columns: Float64Array[], params: IndicatorParams) => IndicatorOutputs;

/** columns 的順序即目錄的 `inputs`（`source` 已換成實際欄位）。 */
const KERNELS: Record<string, Kernel> = {
  sma: ([x], p) => ({ value: kernels.sma(x as Float64Array, p.n as number) }),
  ema: ([x], p) => ({ value: kernels.ema(x as Float64Array, p.n as number) }),
  boll: ([x], p) => kernels.boll(x as Float64Array, p.n as number, p.k as number),
  macd: ([x], p) => kernels.macd(x as Float64Array, p.fast as number, p.slow as number, p.signal as number),
  rsi: ([x], p) => ({ value: kernels.rsi(x as Float64Array, p.n as number) }),
  kd: ([high, low, close], p) =>
    kernels.kd(
      high as Float64Array,
      low as Float64Array,
      close as Float64Array,
      p.n as number,
      p.k_smooth as number,
      p.d_smooth as number,
    ),
  vol_ma: ([volume], p) => ({
    ma_short: kernels.sma(volume as Float64Array, p.short as number),
    ma_long: kernels.sma(volume as Float64Array, p.long as number),
  }),
  bias: ([x], p) => ({ value: extra.bias(x as Float64Array, p.n as number) }),
  wr: ([high, low, close], p) => ({
    value: extra.wr(high as Float64Array, low as Float64Array, close as Float64Array, p.n as number),
  }),
  atr: ([high, low, close], p) => ({
    value: extra.atr(high as Float64Array, low as Float64Array, close as Float64Array, p.n as number, p.smooth as string),
  }),
  dmi: ([high, low, close], p) =>
    extra.dmi(high as Float64Array, low as Float64Array, close as Float64Array, p.n as number, p.adx_smooth as number),
  obv: ([close, volume]) => ({ value: extra.obv(close as Float64Array, volume as Float64Array) }),
};

/**
 * 計算整段序列。
 *
 * @param params 省略的參數用目錄預設值。
 * @throws IndicatorParamError 指標代號或參數違規。
 * @throws IndicatorInputError 缺欄、長度不一或含缺值。
 */
export function compute(id: string, bars: IndicatorBars, params?: Record<string, unknown>): IndicatorOutputs {
  const merged = validateParams(id, params);
  const kernel = KERNELS[id];
  if (!kernel) throw new Error(`目錄中的指標 ${id} 尚未實作`);

  const names = specOf(id).inputs.map((input) =>
    input === "source" ? (merged.source as keyof IndicatorBars) : input,
  );
  const columns = names.map((name) => readColumn(bars, name));
  const mismatch = names.find((_, i) => columns[i]?.length !== columns[0]?.length);
  if (mismatch !== undefined) {
    throw new IndicatorInputError(mismatch, null, `${names.join("／")} 長度必須一致`);
  }
  return kernel(columns, merged);
}
