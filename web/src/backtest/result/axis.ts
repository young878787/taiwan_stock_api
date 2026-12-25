/** 圖表的座標計算（無 DOM）。 */

const NICE = [1, 2, 2.5, 5, 10];
const clean = (value: number): number => Number(value.toPrecision(12));

/** 涵蓋 [min, max] 的整齊刻度，約 count 段。 */
export function niceTicks(min: number, max: number, count: number): number[] {
  const pad = Math.max(0.1, Math.abs(max) * 0.1);
  const [low, high] = min < max ? [min, max] : [min - pad, max + pad];
  const raw = (high - low) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = (NICE.find((n) => n * magnitude >= raw) ?? 10) * magnitude;
  const first = Math.floor(clean(low / step));
  const last = Math.ceil(clean(high / step));
  // `|| 0`：-0 會顯示成「-0%」
  return Array.from({ length: last - first + 1 }, (_, i) => clean((first + i) * step) || 0);
}

const round = (v: number): number => Math.round(v * 100) / 100;

/** SVG path；缺值處斷開。 */
export function linePath(values: readonly (number | null)[], x: (index: number) => number, y: (value: number) => number): string {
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

/** 曲線與基準線之間的區塊。 */
export function areaPath(values: readonly number[], x: (index: number) => number, y: (value: number) => number, base: number): string {
  if (values.length === 0) return "";
  return `${linePath(values, x, y)}L${round(x(values.length - 1))} ${round(y(base))}L${round(x(0))} ${round(y(base))}Z`;
}

/** 長條：貼著基準線的一端是直角，資料端是圓角。 */
export function barPath(x: number, width: number, base: number, end: number, radius = 4): string {
  const height = Math.abs(end - base);
  const r = Math.min(radius, width / 2, height);
  const side = end < base ? 1 : -1; // 1＝往上長
  const [left, right, inner] = [round(x), round(x + width), round(end + side * r)];
  return `M${left} ${round(base)}L${left} ${inner}Q${left} ${round(end)} ${round(x + r)} ${round(end)}L${round(x + width - r)} ${round(end)}Q${right} ${round(end)} ${right} ${inner}L${right} ${round(base)}Z`;
}

/** 每個月最後一個交易日的索引（資料表用）。 */
export function monthEnds(dates: readonly string[]): number[] {
  return dates.flatMap((date, i) => (dates[i + 1]?.slice(0, 7) === date.slice(0, 7) ? [] : [i]));
}

export interface XLabel {
  index: number;
  label: string;
  anchor: "start" | "middle" | "end";
}

/** 橫軸標籤：跨年時標每年第一個交易日，擠不下就隔幾年標一次；不到兩年標頭尾日期。 */
export function yearStarts(dates: readonly string[], width: number, room = 44): XLabel[] {
  const last = dates.length - 1;
  if (last < 0) return [];
  const starts = dates.flatMap((date, i) => (i > 0 && dates[i - 1]?.slice(0, 4) !== date.slice(0, 4) ? [i] : []));
  if (starts.length < 2) {
    if (last === 0) return [{ index: 0, label: dates[0] as string, anchor: "start" }];
    return [
      { index: 0, label: dates[0] as string, anchor: "start" },
      { index: last, label: dates[last] as string, anchor: "end" },
    ];
  }
  const labels: XLabel[] = [];
  let free = 0;
  for (const index of starts) {
    const at = (width * index) / last;
    if (at < free || at > width - room / 2) continue;
    labels.push({ index, label: (dates[index] as string).slice(0, 4), anchor: "middle" });
    free = at + room;
  }
  return labels;
}
