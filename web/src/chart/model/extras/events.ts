/** 除權息標記：事件 → 落在哪一根、標什麼字。 */
import type { AdjustEvent } from "../../../data";
import type { ChartBar } from "../../port";
import { dayOf } from "../intraday";

type Kind = NonNullable<AdjustEvent["kind"]>;

/** 標記字與說明；沒有股利金額，不得寫成「股利」。 */
const KINDS: Record<Kind, readonly [mark: string, name: string]> = {
  cash_dividend: ["息", "除息"],
  stock_dividend: ["權", "除權"],
  cash_and_stock: ["權息", "除權息"],
  capital_reduction: ["減", "減資"],
  split: ["割", "分割或面額變更"],
  other: ["他", "其他調整"],
};
export const eventName = ({ kind = "other" }: AdjustEvent): string => KINDS[kind][1];

export interface EventMark {
  /** 第幾根。 */
  index: number;
  /** 依日期遞增。 */
  events: AdjustEvent[];
  text: string;
}

/** 事件標在 ex_date 所在的那根；當天沒有成交時標在恢復交易的那根（和漲跌的基準一致）。同根合併。 */
export function placeEvents(events: readonly AdjustEvent[], bars: readonly ChartBar[]): EventMark[] {
  const marks: EventMark[] = [];
  const first = dayOf(bars[0]?.firstDate ?? "");
  let index = 0;
  for (const event of [...events].sort((a, b) => a.ex_date.localeCompare(b.ex_date))) {
    if (event.ex_date < first) continue;
    while (index < bars.length && (bars[index] as ChartBar).date < event.ex_date) index++;
    if (index === bars.length) break;
    const last = marks.at(-1);
    if (last?.index === index) last.events.push(event);
    else marks.push({ index, events: [event], text: "" });
  }
  for (const mark of marks) {
    const [only] = mark.events;
    mark.text = mark.events.length > 1 ? String(mark.events.length) : KINDS[only?.kind ?? "other"][0];
  }
  return marks;
}

/** 與相鄰標記的距離小於這個值就只畫圓點。 */
export const MARK_SPACING = 18;

/** 各標記的 x（遞增）→ 是否只畫圓點。 */
export const crowded = (xs: readonly number[]): boolean[] =>
  xs.map((x, i) => x - (xs[i - 1] ?? -Infinity) < MARK_SPACING || (xs[i + 1] ?? Infinity) - x < MARK_SPACING);
