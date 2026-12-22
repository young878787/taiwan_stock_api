/** 淨值曲線的座標計算（無 DOM）。 */

const NICE = [1, 2, 2.5, 5, 10];
const clean = (value: number): number => Number(value.toFixed(10));

/** 涵蓋 [min, max] 的整齊刻度，約 count 段。 */
export function niceTicks(min: number, max: number, count: number): number[] {
  const [low, high] = min < max ? [min, max] : [min - 0.1, max + 0.1];
  const raw = (high - low) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = (NICE.find((n) => n * magnitude >= raw) ?? 10) * magnitude;
  const first = Math.floor(clean(low / step));
  const last = Math.ceil(clean(high / step));
  return Array.from({ length: last - first + 1 }, (_, i) => clean((first + i) * step));
}

/** SVG path；缺值處斷開。 */
export function linePath(values: readonly (number | null)[], x: (index: number) => number, y: (value: number) => number): string {
  const round = (v: number) => Math.round(v * 100) / 100;
  let path = "";
  let pen = "M";
  values.forEach((value, i) => {
    if (value === null) {
      pen = "M";
      return;
    }
    path += `${pen}${round(x(i))} ${round(y(value))}`;
    pen = "L";
  });
  return path;
}

/** 每個月最後一個交易日的索引（資料表用）。 */
export function monthEnds(dates: readonly string[]): number[] {
  return dates.flatMap((date, i) => (dates[i + 1]?.slice(0, 7) === date.slice(0, 7) ? [] : [i]));
}
