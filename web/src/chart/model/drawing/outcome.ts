/**
 * 部位進場後的走勢：由進場日起逐根日 K 判定先碰到停利還是停損。
 * 價格一律換成「進場日基準」的復權價（除息缺口不得算成觸及停損）；週、月圖也用日 K 判定。
 */
import type { AdjustEvent } from "../../../data";
import type { ChartBar, PositionSide } from "../../port";

export interface Outcome {
  /** open＝還沒碰到；ambiguous＝日 K 無法判定先後。 */
  kind: "target" | "stop" | "ambiguous" | "open";
  /** 結束（或目前走到）的日期。 */
  date: string;
  /** 該時點的價格（進場日基準）。 */
  price: number;
}

export interface OutcomeInput {
  side: PositionSide;
  entry: number;
  target: number;
  stop: number;
  entryDate: string;
  /** 部位右緣（含）；之後的走勢不看。 */
  endDate: string;
}

const EPSILON = 1e-9;

/** 進場日之後還沒有資料時為 null。days 為日 K 原始價。 */
export function positionOutcome(input: OutcomeInput, days: readonly ChartBar[], events: readonly AdjustEvent[]): Outcome | null {
  const { side, entry, target, stop, entryDate, endDate } = input;
  const long = side === "long";
  const pending = events.filter((e) => e.ex_date > entryDate).sort((a, b) => (a.ex_date < b.ex_date ? -1 : 1));
  let factor = 1;
  let next = 0;
  let reached: Outcome | null = null;

  for (let i = firstOnOrAfter(days, entryDate); i < days.length; i++) {
    const day = days[i] as ChartBar;
    if (day.date > endDate) break;
    for (let event = pending[next]; event && event.ex_date <= day.date; event = pending[++next]) {
      factor *= event.prev_close / event.ref_price;
    }
    const [high, low] = [day.high * factor, day.low * factor];
    const hitTarget = long ? high >= target - EPSILON * entry : low <= target + EPSILON * entry;
    const hitStop = long ? low <= stop + EPSILON * entry : high >= stop - EPSILON * entry;
    // 進場當天的高低點可能發生在進場之前，同樣分不出先後
    if ((hitTarget && hitStop) || ((hitTarget || hitStop) && day.date <= entryDate)) {
      return { kind: "ambiguous", date: day.date, price: day.close * factor };
    }
    if (hitTarget) return { kind: "target", date: day.date, price: target };
    if (hitStop) return { kind: "stop", date: day.date, price: stop };
    reached = { kind: "open", date: day.date, price: day.close * factor };
  }
  return reached;
}

function firstOnOrAfter(days: readonly ChartBar[], date: string): number {
  let low = 0;
  let high = days.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if ((days[mid] as ChartBar).date < date) low = mid + 1;
    else high = mid;
  }
  return low;
}
