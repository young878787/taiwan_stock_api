/**
 * 部位規劃試算。價格一律原始價（實際下單價）；不含手續費與證交稅（畫面上註明）。
 */
import type { PositionSide, PositionSummary } from "../../port";

const SHARES_PER_LOT = 1000;

const money = (value: number): number => Math.round(value * 100) / 100;

function problemOf(side: PositionSide, entry: number, target: number, stop: number): string | null {
  const direction = side === "long" ? 1 : -1;
  const [above, below] = side === "long" ? ["高於", "低於"] : ["低於", "高於"];
  if ((stop - entry) * direction >= 0) return `停損需${below}進場價`;
  if ((target - entry) * direction <= 0) return `目標需${above}進場價`;
  return null;
}

export function summarizePosition(
  side: PositionSide,
  entry: number,
  target: number,
  stop: number,
  qtyLots: number,
): PositionSummary {
  const shares = qtyLots * SHARES_PER_LOT;
  const riskTwd = money(Math.abs(entry - stop) * shares);
  const rewardTwd = money(Math.abs(target - entry) * shares);
  const problem = problemOf(side, entry, target, stop);
  return {
    side,
    entry,
    target,
    stop,
    qtyLots,
    shares,
    amountTwd: money(entry * shares),
    riskTwd,
    rewardTwd,
    riskReward: problem === null ? Math.abs(target - entry) / Math.abs(entry - stop) : null,
    problem,
  };
}

/** 千分位；不依賴瀏覽器語系。 */
export const thousands = (value: number): string =>
  String(Math.round(value)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");

const price = (value: number): string => String(Math.round(value * 100) / 100);

const percent = (from: number, to: number): string => {
  const change = (to / from - 1) * 100;
  return `${change >= 0 ? "+" : ""}${change.toFixed(2)}%`;
};

export function positionLabels(s: PositionSummary): { entry: string; target: string; stop: string; ratio: string } {
  return {
    entry: `${s.side === "long" ? "多" : "空"}進場 ${price(s.entry)}｜${s.qtyLots} 張｜${thousands(s.amountTwd)} 元`,
    target: `目標 ${price(s.target)}（${percent(s.entry, s.target)}）${thousands(s.rewardTwd)} 元`,
    stop: `停損 ${price(s.stop)}（${percent(s.entry, s.stop)}）${thousands(s.riskTwd)} 元`,
    ratio: s.riskReward === null ? (s.problem ?? "") : `風報比 ${s.riskReward.toFixed(2)}（未含成本）`,
  };
}
