/** 顯示用格式（數字一律帶單位）與指標定義。定義需與 `kstock/backtest/engine.py` 的算法一致。 */
import type { BacktestResult } from "../data";

const EMPTY = "—";

export function percent(value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined) return EMPTY;
  const scaled = Math.abs(value * 100) < 0.005 ? 0 : value * 100;
  return `${signed && scaled > 0 ? "+" : ""}${scaled.toFixed(2)}%`;
}

export function percentagePoints(value: number | null | undefined): string {
  if (value === null || value === undefined) return EMPTY;
  return `${value > 0 ? "+" : ""}${(value * 100).toFixed(2)} 個百分點`;
}

/** 費率：保留到小數 4 位、去掉多餘的 0（0.1425%、0.3%）。 */
export const rate = (value: number): string => `${Number((value * 100).toFixed(4))}%`;

export const price = (value: number | null): string => (value === null ? EMPTY : value.toFixed(2));

export const twd = (value: number): string => `${Math.round(value).toLocaleString("en-US")} 元`;

export const CATEGORY_LABELS: Record<BacktestResult["category"], string> = {
  stock: "股票",
  etf: "ETF",
  etn: "ETN",
  bond_etf: "債券 ETF",
};

export const HELD_LABEL = "買進持有（同標的）";

/** 報酬用的價格口徑；沒有任何復權事件資料時不得稱為含息。 */
export const RETURN_BASIS: Record<BacktestResult["conventions"]["returns"], string> = {
  backward_adjusted_total_return: "向後復權含息價",
  unadjusted_price_return: "原始收盤價（無復權事件資料，未含息、未處理減資分割）",
};

type Performance = BacktestResult["metrics"]["net"];

export interface MetricSpec {
  key: keyof Performance;
  label: string;
  definition: string;
  format(value: number | null | undefined): string;
}

const orEmpty = (format: (value: number) => string) => (value: number | null | undefined) =>
  value === null || value === undefined ? EMPTY : format(value);

export const METRICS: MetricSpec[] = [
  {
    key: "total_return",
    label: "總報酬",
    definition: "期末淨值 ÷ 期初淨值（1.0）− 1。",
    format: (v) => percent(v, true),
  },
  {
    key: "annual_return",
    label: "年化報酬",
    definition: "（1＋總報酬）^（252 ÷ 期間交易日數）− 1。",
    format: (v) => percent(v, true),
  },
  {
    key: "max_drawdown",
    label: "最大回撤（MDD）",
    definition: "淨值自歷史高點（含起點）回落的最大幅度，以正值表示。",
    format: (v) => percent(v),
  },
  {
    key: "sharpe",
    label: "Sharpe",
    definition: "日報酬平均 ÷ 日報酬標準差 × √252；無風險利率以 0 計。",
    format: orEmpty((v) => v.toFixed(2)),
  },
  { key: "volatility", label: "年化波動", definition: "日報酬標準差 × √252。", format: (v) => percent(v) },
  {
    key: "trade_count",
    label: "進出場次數",
    definition: "部位改變的次數：進場、出場各計 1 次。",
    format: orEmpty((v) => `${v} 次`),
  },
  {
    key: "win_rate",
    label: "持倉日勝率",
    definition: "報酬不為 0 的交易日中，報酬為正的比例；不是逐筆交易的勝率。",
    format: (v) => percent(v),
  },
  { key: "exposure", label: "持倉日占比", definition: "持有部位的交易日占全部交易日的比例。", format: (v) => percent(v) },
];
