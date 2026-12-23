/**
 * 指標演算法。定義見 `contracts/indicators.json`；輸入已由呼叫端驗證為有限值，輸出暖機期為 NaN。
 *
 * 視窗類一律逐窗直接計算而不用滾動累加：沒有累積誤差，平盤視窗的布林寬度與 RSV 不受歷史值影響。
 * 代價是 O(根數 × 視窗)，上限參數下 5,000 根仍在預算內（見 indicators.bench.ts）。
 */

export const blank = (length: number): Float64Array => new Float64Array(length).fill(Number.NaN);

export function sma(x: Float64Array, n: number): Float64Array {
  const out = blank(x.length);
  for (let i = n - 1; i < x.length; i++) {
    let sum = 0;
    for (let j = i - n + 1; j <= i; j++) sum += x[j] as number;
    out[i] = sum / n;
  }
  return out;
}

/** 自 `start` 起的 EMA，以前 n 個值的 SMA 為種子。 */
function emaFrom(x: Float64Array, n: number, start: number): Float64Array {
  const out = blank(x.length);
  if (x.length - start < n) return out;
  const alpha = 2 / (n + 1);
  const seedEnd = start + n - 1;
  let prev = 0;
  for (let i = start; i <= seedEnd; i++) prev += x[i] as number;
  prev /= n;
  out[seedEnd] = prev;
  for (let i = seedEnd + 1; i < x.length; i++) {
    prev = alpha * (x[i] as number) + (1 - alpha) * prev;
    out[i] = prev;
  }
  return out;
}

export function ema(x: Float64Array, n: number): Float64Array {
  return emaFrom(x, n, 0);
}

export function boll(x: Float64Array, n: number, k: number): { mid: Float64Array; upper: Float64Array; lower: Float64Array } {
  const mid = sma(x, n);
  const upper = blank(x.length);
  const lower = blank(x.length);
  for (let i = n - 1; i < x.length; i++) {
    const mean = mid[i] as number;
    let squares = 0;
    for (let j = i - n + 1; j <= i; j++) {
      const diff = (x[j] as number) - mean;
      squares += diff * diff;
    }
    const sd = Math.sqrt(squares / n);
    upper[i] = mean + k * sd;
    lower[i] = mean - k * sd;
  }
  return { mid, upper, lower };
}

export function macd(
  x: Float64Array,
  fast: number,
  slow: number,
  signal: number,
): { dif: Float64Array; signal: Float64Array; hist: Float64Array } {
  const slowLine = ema(x, slow);
  // fast < slow，所以 slow 暖機期的 NaN 會傳到 dif，dif 自索引 slow−1 起有值
  const dif = ema(x, fast).map((v, i) => v - (slowLine[i] as number));
  const signalLine = emaFrom(dif, signal, slow - 1);
  const hist = dif.map((v, i) => v - (signalLine[i] as number));
  return { dif, signal: signalLine, hist };
}

export function rsi(x: Float64Array, n: number): Float64Array {
  const out = blank(x.length);
  if (x.length <= n) return out;
  let avgGain = 0;
  let avgLoss = 0;
  for (let i = 1; i <= n; i++) {
    const d = (x[i] as number) - (x[i - 1] as number);
    avgGain += Math.max(d, 0);
    avgLoss += Math.max(-d, 0);
  }
  avgGain /= n;
  avgLoss /= n;
  for (let i = n; i < x.length; i++) {
    if (i > n) {
      const d = (x[i] as number) - (x[i - 1] as number);
      avgGain = (avgGain * (n - 1) + Math.max(d, 0)) / n;
      avgLoss = (avgLoss * (n - 1) + Math.max(-d, 0)) / n;
    }
    if (avgLoss === 0) out[i] = avgGain > 0 ? 100 : 50;
    else out[i] = 100 - 100 / (1 + avgGain / avgLoss);
  }
  return out;
}

export function kd(
  high: Float64Array,
  low: Float64Array,
  close: Float64Array,
  n: number,
  kSmooth: number,
  dSmooth: number,
): { k: Float64Array; d: Float64Array } {
  const kOut = blank(close.length);
  const dOut = blank(close.length);
  let k = 50;
  let d = 50;
  for (let i = n - 1; i < close.length; i++) {
    let highest = high[i] as number;
    let lowest = low[i] as number;
    for (let j = i - n + 1; j < i; j++) {
      highest = Math.max(highest, high[j] as number);
      lowest = Math.min(lowest, low[j] as number);
    }
    const rsv = highest === lowest ? 50 : (((close[i] as number) - lowest) / (highest - lowest)) * 100;
    k = (k * (kSmooth - 1)) / kSmooth + rsv / kSmooth;
    d = (d * (dSmooth - 1)) / dSmooth + k / dSmooth;
    kOut[i] = k;
    dOut[i] = d;
  }
  return { k: kOut, d: dOut };
}
