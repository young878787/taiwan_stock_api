/** 一根 K 棒相對前一根的漲跌；除權息當根以參考價為基準，缺口不得算成下跌。 */
import type { AdjustEvent } from "../../data";
import type { AdjustView, ChartBar } from "../port";

export interface BarChange {
  /** 比較基準；沒有前一根時為 null。 */
  base: number | null;
  change: number | null;
  changePct: number | null;
  /** 這一根之內有除權息（原始價檢視才需要標示）。 */
  exDividend: boolean;
}

export function barChange(
  bars: readonly ChartBar[],
  index: number,
  adjust: AdjustView,
  events: readonly AdjustEvent[],
): BarChange {
  const bar = bars[index];
  const previous = bars[index - 1];
  if (!bar || !previous) return { base: null, change: null, changePct: null, exDividend: false };
  // 前復權的前一根已經換算到同一基準；原始價要自己乘上期間內各事件的比值
  const crossed = adjust === "none" ? events.filter((e) => e.ex_date > previous.date && e.ex_date <= bar.date) : [];
  const [only] = crossed;
  const base =
    crossed.length === 1 && only && only.prev_close === previous.close
      ? only.ref_price
      : crossed.reduce((price, e) => price * (e.ref_price / e.prev_close), previous.close);
  const change = Math.round((bar.close - base) * 10_000) / 10_000;
  return { base, change, changePct: (change / base) * 100, exDividend: crossed.length > 0 };
}
