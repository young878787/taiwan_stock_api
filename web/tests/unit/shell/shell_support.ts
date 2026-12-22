/** 外殼測試共用：標的清單與一根 K 棒的完整資訊。 */
import type { CrosshairInfo } from "../../../src/chart";
import type { SymbolItem } from "../../../src/ui/state/symbol_search";

export const symbol = (code: string, name: string): SymbolItem => ({
  symbol: code,
  name,
  market: "TSE",
  category: "stock",
  industry: null,
  list_date: null,
  delist_date: null,
  status: "active",
});

export function row(date: string, patch: Partial<CrosshairInfo> = {}): CrosshairInfo {
  return {
    bar: { date, firstDate: date, open: 1080, high: 1090, low: 1070.5, close: 1085, volumeShares: 31_204_567, turnoverTwd: 33_812_345_678, provisional: false },
    base: 1075,
    change: 10,
    changePct: (10 / 1075) * 100,
    exDividend: false,
    indicators: [
      { index: 0, id: "sma", params: { n: 20, source: "close" }, values: { value: 1012.123456789 }, colors: { value: "#e8890c" } },
      { index: 2, id: "kd", params: { n: 9, k_smooth: 3, d_smooth: 3 }, values: { k: 80.5, d: null }, colors: { k: "#111111", d: "#222222" } },
      { index: 3, id: "vol_ma", params: { short: 5, long: 20 }, values: { ma_short: 1234.5, ma_long: 2_000_000 }, colors: {} },
    ],
    chips: [{ kind: "institutional", values: { total: null, foreign: 1_500_000, investment_trust: -300_000, dealer: 34_000 }, missingDays: 2 }],
    compare: [{ symbol: "2317", color: "#4c6ef5", changePct: -1.234, close: 212.5, since: null }],
    ...patch,
  };
}
