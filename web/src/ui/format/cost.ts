/**
 * 部位規劃的含手續費、證交稅估算；費率一律取自 `contracts/cost_schedule.json`。
 * 假設：手續費按法定上限（未折讓）且每邊有最低收費；不含滑價與融資融券費用；不考慮當沖減半。
 */
import schedule from "../../../../contracts/cost_schedule.json";
import type { PositionSummary } from "../../chart";
import type { SymbolMeta } from "../../data";

export interface NetEstimate {
  commissionRate: number;
  taxRate: number;
  /** 稅率所在區段尚未完成立法（保守假設）。 */
  pending: boolean;
  /** 停損時含成本的虧損（元，正值）。 */
  risk: number;
  /** 到目標時扣成本的獲利（元）。 */
  reward: number;
  /** 方向錯誤或扣成本後沒有獲利時為 null。 */
  riskReward: number | null;
}

/** 依「成交日」查表（此處以今天估算）。 */
function entryOf(category: SymbolMeta["category"], date: string) {
  return schedule.entries.find(
    (e) => e.category === category && e.effective_from <= date && (e.effective_to === null || date <= e.effective_to),
  );
}

export function estimateNet(position: PositionSummary, category: SymbolMeta["category"], date: string): NetEstimate | null {
  const entry = entryOf(category, date);
  if (!entry) return null;
  const { commission_rate: commissionRate, min_fee_twd: minFee, sell_tax_rate: taxRate } = entry;
  const fee = (price: number) => Math.max(minFee, price * position.shares * commissionRate);
  // 多單在出場時賣出、空單在進場時賣出
  const cost = (exit: number) =>
    fee(position.entry) + fee(exit) + (position.side === "long" ? exit : position.entry) * position.shares * taxRate;
  const risk = position.riskTwd + cost(position.stop);
  const reward = position.rewardTwd - cost(position.target);
  return {
    commissionRate,
    taxRate,
    pending: entry.status !== "enacted",
    risk,
    reward,
    riskReward: position.problem === null && reward > 0 ? reward / risk : null,
  };
}
