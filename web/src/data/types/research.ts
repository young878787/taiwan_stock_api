// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { DataVersion, IsoDate, NullableIsoDate, StockSymbol } from "./market";

/**
 * GET /api/v2/universe/market-cap
 * 市值排名。市值＝快照日（as_of）收盤原始價 × 同一天的發行股數；快照日無成交價時往前 30 個日曆日取最後收盤（price_date）。只排普通股。
 */
export interface MarketCapResponse {
  schema_version: 1;
  data_version: DataVersion;
  requested_date: NullableIsoDate;
  as_of: IsoDate;
  market: "all" | "TSE" | "OTC";
  /**
   * 該市場範圍內可排名的普通股數
   */
  eligible_count: number;
  /**
   * @maxItems 500
   */
  items: {
    rank: number;
    symbol: StockSymbol;
    name: string;
    market: "TSE" | "OTC";
    industry: string | null;
    /**
     * 原始價（未復權），元
     */
    close: number;
    price_date: IsoDate;
    /**
     * 快照日的發行股數，股
     */
    shares_issued: number;
    /**
     * 元
     */
    market_cap_twd: number;
  }[];
}
/**
 * GET /api/v2/research/reports/{name}
 * 單篇 qlab 報告：Markdown 原文與交易明細 CSV 檔名清單；CSV 內容由 GET /api/v2/research/reports/{name}/trades/{file} 以 text/csv 取得。
 */
export interface ResearchReport {
  name: string;
  markdown: string;
  trades: string[];
}
/**
 * GET /api/v2/research/reports
 * qlab 報告清單（v1 唯讀檢視）；單篇見 research_report.schema.json；trades 為該報告的交易明細 CSV 檔名清單。
 */
export interface ResearchReportsResponse {
  reports: {
    name: string;
    title: string;
    kind: "factor_report" | "backtest_report" | "exec_timing_report" | "oos_report" | "other";
    updated_at: string;
    trades?: string[];
  }[];
}
