/** 乖離率、威廉指標、ATR、DMI、OBV 的演算法；慣例同 `kernels`（輸入皆為有限值，暖機期為 NaN）。 */
import { blank, sma } from "./kernels";

export function bias(x: Float64Array, n: number): Float64Array {
  const mean = sma(x, n);
  return x.map((v, i) => ((v - (mean[i] as number)) / (mean[i] as number)) * 100);
}

export function wr(high: Float64Array, low: Float64Array, close: Float64Array, n: number): Float64Array {
  const out = blank(close.length);
  for (let i = n - 1; i < close.length; i++) {
    let highest = high[i] as number;
    let lowest = low[i] as number;
    for (let j = i - n + 1; j < i; j++) {
      highest = Math.max(highest, high[j] as number);
      lowest = Math.min(lowest, low[j] as number);
    }
    out[i] = highest === lowest ? -50 : (((close[i] as number) - highest) / (highest - lowest)) * 100;
  }
  return out;
}

/** 首根沒有昨收，取高−低。 */
function trueRange(high: Float64Array, low: Float64Array, close: Float64Array): Float64Array {
  return high.map((h, i) => {
    const l = low[i] as number;
    if (i === 0) return h - l;
    const previous = close[i - 1] as number;
    return Math.max(h - l, Math.abs(h - previous), Math.abs(l - previous));
  });
}

/** Wilder 平滑：自 `start` 起前 n 個的平均為種子，之後 s = (s₋₁·(n−1) + x) / n。 */
function wilder(x: Float64Array, n: number, start = 0): Float64Array {
  const out = blank(x.length);
  if (x.length - start < n) return out;
  const seedEnd = start + n - 1;
  let prev = 0;
  for (let i = start; i <= seedEnd; i++) prev += x[i] as number;
  prev /= n;
  out[seedEnd] = prev;
  for (let i = seedEnd + 1; i < x.length; i++) {
    prev = (prev * (n - 1) + (x[i] as number)) / n;
    out[i] = prev;
  }
  return out;
}

export function atr(high: Float64Array, low: Float64Array, close: Float64Array, n: number, smooth: string): Float64Array {
  const range = trueRange(high, low, close);
  return smooth === "sma" ? sma(range, n) : wilder(range, n);
}

/** part / whole × 100；分母為 0 取 0，暖機期的 NaN 照傳。 */
const percentOf = (part: Float64Array, whole: Float64Array): Float64Array =>
  part.map((v, i) => (whole[i] === 0 ? 0 : (v / (whole[i] as number)) * 100));

export function dmi(
  high: Float64Array,
  low: Float64Array,
  close: Float64Array,
  n: number,
  adxSmooth: number,
): { plus_di: Float64Array; minus_di: Float64Array; adx: Float64Array } {
  const plusMove = new Float64Array(close.length);
  const minusMove = new Float64Array(close.length);
  for (let i = 1; i < close.length; i++) {
    const up = (high[i] as number) - (high[i - 1] as number);
    const down = (low[i - 1] as number) - (low[i] as number);
    if (up > down && up > 0) plusMove[i] = up;
    if (down > up && down > 0) minusMove[i] = down;
  }
  // 首根沒有前一根，不參與平滑
  const range = wilder(trueRange(high, low, close), n, 1);
  const plus = percentOf(wilder(plusMove, n, 1), range);
  const minus = percentOf(wilder(minusMove, n, 1), range);
  const gap = plus.map((v, i) => Math.abs(v - (minus[i] as number)));
  const total = plus.map((v, i) => v + (minus[i] as number));
  return { plus_di: plus, minus_di: minus, adx: wilder(percentOf(gap, total), adxSmooth, n) };
}

export function obv(close: Float64Array, volume: Float64Array): Float64Array {
  const out = new Float64Array(close.length);
  for (let i = 1; i < close.length; i++) {
    const direction = Math.sign((close[i] as number) - (close[i - 1] as number));
    out[i] = (out[i - 1] as number) + direction * (volume[i] as number);
  }
  return out;
}
