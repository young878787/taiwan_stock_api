/**
 * 週／月 K 重採樣（規則與裁判見 contracts/fixtures/resample/）：
 *
 * - 週＝ISO 週（週一起算，跨年同週同桶）；月＝曆月。
 * - 開＝第一根開、高＝最高、低＝最低、收＝最後一根收；量與金額加總（缺值以 0 計，整桶都缺才缺）。
 * - 無成交列（開高低收任一缺值）不參與價格，量額照樣加總；整桶無成交時四個價格皆缺值。
 * - 桶的日期＝桶內最後一個交易日（含無成交列）。
 * - 復權由呼叫端先做完再傳入（不可先重採樣再乘因子）。
 */

/** 欄式日 K；價格以元表示，缺值 = NaN；date 為 1970-01-01 起的日數。 */
export interface DailySeries {
  date: Int32Array;
  open: Float64Array;
  high: Float64Array;
  low: Float64Array;
  close: Float64Array;
  volumeShares: Float64Array;
  turnoverTwd: Float64Array;
}

export interface PeriodSeries extends DailySeries {
  firstDate: Int32Array;
  /** 暫值量落在桶內。 */
  provisional: boolean[];
}

export type BucketInterval = "1d" | "1w" | "1mo";

/** 同一桶的鍵；鍵值隨時間遞增且相鄰的桶相差 1。 */
export function bucketKey(days: number, interval: BucketInterval): number {
  if (interval === "1d") return days;
  // 1970-01-01 是星期四：加 3 之後每 7 天一組即為週一起算的週
  if (interval === "1w") return Math.floor((days + 3) / 7);
  const date = new Date(days * 86_400_000);
  return date.getUTCFullYear() * 12 + date.getUTCMonth();
}

export function resample(daily: DailySeries, interval: BucketInterval, provisionalDays: number | null): PeriodSeries {
  const n = daily.date.length;
  for (let i = 1; i < n; i++) {
    if ((daily.date[i] as number) <= (daily.date[i - 1] as number)) throw new Error("日期必須嚴格遞增");
  }

  if (interval === "1d") {
    return { ...daily, firstDate: daily.date, provisional: Array.from(daily.date, (d) => d === provisionalDays) };
  }

  const starts: number[] = [];
  let previous = NaN;
  for (let i = 0; i < n; i++) {
    const key = bucketKey(daily.date[i] as number, interval);
    if (key !== previous) starts.push(i);
    previous = key;
  }

  const size = starts.length;
  const out: PeriodSeries = {
    date: new Int32Array(size),
    firstDate: new Int32Array(size),
    open: new Float64Array(size),
    high: new Float64Array(size),
    low: new Float64Array(size),
    close: new Float64Array(size),
    volumeShares: new Float64Array(size),
    turnoverTwd: new Float64Array(size),
    provisional: new Array<boolean>(size),
  };

  for (let b = 0; b < size; b++) {
    const start = starts[b] as number;
    const end = starts[b + 1] ?? n;
    let open = NaN;
    let high = NaN;
    let low = NaN;
    let close = NaN;
    let volume = NaN;
    let turnover = NaN;
    let provisional = false;
    for (let i = start; i < end; i++) {
      const o = daily.open[i] as number;
      const h = daily.high[i] as number;
      const l = daily.low[i] as number;
      const c = daily.close[i] as number;
      if (!(Number.isNaN(o) || Number.isNaN(h) || Number.isNaN(l) || Number.isNaN(c))) {
        if (Number.isNaN(open)) {
          open = o;
          high = h;
          low = l;
        } else {
          high = Math.max(high, h);
          low = Math.min(low, l);
        }
        close = c;
      }
      volume = addPresent(volume, daily.volumeShares[i] as number);
      turnover = addPresent(turnover, daily.turnoverTwd[i] as number);
      if (daily.date[i] === provisionalDays) provisional = true;
    }
    out.date[b] = daily.date[end - 1] as number;
    out.firstDate[b] = daily.date[start] as number;
    out.open[b] = open;
    out.high[b] = high;
    out.low[b] = low;
    out.close[b] = close;
    out.volumeShares[b] = volume;
    out.turnoverTwd[b] = turnover;
    out.provisional[b] = provisional;
  }
  return out;
}

/** 缺值（NaN）不計入；兩者都缺才缺。 */
function addPresent(sum: number, value: number): number {
  if (Number.isNaN(value)) return sum;
  return Number.isNaN(sum) ? value : sum + value;
}
