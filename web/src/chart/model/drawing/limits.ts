/**
 * 漲跌停價（tw-market-quant §2、§3、§5）：基準為前收，除權息日為參考價（取最近檔位），
 * 漲跌幅 10%（2015-06-01 前 7%），再依升降單位往內取。
 */
import type { AdjustEvent } from "../../../data";
import type { ChartBar } from "../../port";
import { snapToTick } from "../ticks";
import type { Timeline } from "../timeline";

export interface LimitPrices {
  base: number;
  up: number;
  down: number;
  /** 基準為除權息參考價。 */
  exDividend: boolean;
}

/** 新上市櫃普通股前 5 個交易日沒有漲跌幅限制；沒有上市日資料，序列最前面這幾天一律不給。 */
const UNLIMITED_DAYS = 5;

const rateOn = (date: string): number => (date >= "2015-06-01" ? 10 : 7);

/** days 為日 K 原始價。無法判定（資料起點、超過下一個交易日）時為 null，不猜。 */
export function limitPrices(
  date: string,
  days: readonly ChartBar[],
  timeline: Timeline,
  events: readonly AdjustEvent[],
): LimitPrices | null {
  const index = timeline.indexOf(date);
  if (index < UNLIMITED_DAYS || index > days.length) return null;
  // 停牌日沒有 K 棒：索引落在前一根，那一根就是前收
  const previous = days[index] !== undefined && days[index].date < date ? days[index] : days[index - 1];
  if (!previous) return null;
  const crossed = events.filter((e) => e.ex_date > previous.date && e.ex_date <= date);
  const reference = crossed.reduce((price, e) => price * (e.ref_price / e.prev_close), previous.close);
  const base = crossed.length > 0 ? snapToTick(reference, "stock", date) : previous.close;
  const rate = rateOn(date);
  return {
    base,
    up: snapToTick((base * (100 + rate)) / 100, "stock", date, "down"),
    down: snapToTick((base * (100 - rate)) / 100, "stock", date, "up"),
    exDividend: crossed.length > 0,
  };
}
