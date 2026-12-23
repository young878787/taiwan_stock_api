/** 在設定面板直接改錨點的日期與價格（原始價）。 */
import type { DrawingPoint } from "../../data";
import { snapToTick, type TickRule } from "../../chart/model/ticks";
import type { DrawingTool } from "../../chart";
import { TRAITS } from "./tools";

export interface PointEdit {
  time?: string;
  price?: number;
}

const DATE = /^(19|20)\d{2}-\d{2}-\d{2}$/;

/** 不是交易日就取前一個交易日；資料範圍以外的日期維持原樣（線可以畫到未來）。 */
export function tradingDay(date: string, days: readonly string[]): string {
  const [first, last] = [days[0], days.at(-1)];
  if (!first || !last || date < first || date > last) return date;
  return days.findLast((day) => day <= date) as string;
}

/** 只改日期，分K 上畫的時刻不變。days＝目前的日 K（或分K）日期；週、月 K 時給空陣列。不合法時為 null。 */
export function editPoint(
  tool: DrawingTool,
  points: readonly DrawingPoint[],
  index: number,
  { time, price }: PointEdit,
  days: readonly string[],
  rule: TickRule,
): DrawingPoint[] | null {
  const target = points[index];
  if (!target) return null;
  if (time !== undefined && !DATE.test(time)) return null;
  if (price !== undefined && !(Number.isFinite(price) && price >= 0.01)) return null;
  const position = TRAITS[tool].content === "position";
  const day = time === undefined ? undefined : tradingDay(time, days);
  return points.map((point, i) => {
    // 部位的停利與停損共用右緣
    const moved = day !== undefined && (i === index || (position && index > 0 && i > 0));
    const next: DrawingPoint = moved ? { time: day, ...(point.clock !== undefined && { clock: point.clock }), price_raw: point.price_raw } : { ...point };
    if (price !== undefined && i === index) {
      const entry = points[0]?.time ?? target.time;
      next.price_raw = position ? snapToTick(price, rule, entry) : Math.round(price * 10_000) / 10_000;
    }
    return next;
  });
}
