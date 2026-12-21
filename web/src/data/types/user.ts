// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { StockSymbol } from "./market";

export interface DrawingItem {
  id: string;
  tool:
    | "trend_line"
    | "horizontal_line"
    | "ray"
    | "parallel_channel"
    | "fib_retracement"
    | "rectangle"
    | "text"
    | "long_position"
    | "short_position";
  /**
   * @minItems 1
   * @maxItems 3
   */
  points: DrawingPoint[];
  /**
   * 建立時的顯示模式（僅供稽核；錨點永遠是原始價）
   */
  created_mode: "raw" | "forward";
  style?: DrawingStyle;
  text?: string;
  locked?: boolean;
  visible?: boolean;
  /**
   * 工具專屬參數：fib_retracement 的 levels；long/short_position 的 qty_lots（張，1 張 = 1000 股）
   */
  params?: {
    /**
     * @minItems 1
     * @maxItems 20
     */
    levels?: number[];
    qty_lots?: number;
  };
  created_at: string;
  updated_at?: string;
}
export interface DrawingPoint {
  /**
   * 交易日 YYYY-MM-DD；可為最後資料日之後的日期（延伸到未來的線）
   */
  time: string;
  /**
   * 原始價（元，未復權）
   */
  price_raw: number;
}
export interface DrawingStyle {
  color?: string;
  width?: number;
  dash?: "solid" | "dashed" | "dotted";
  fill?: string;
}
/**
 * 單一標的的線條集合（D7）
 * PUT/GET /api/v2/user/drawings/{symbol} 的本體。錨點一律存原始價（price_raw）＋交易日：前復權顯示時依錨點日期的因子換算，除息後舊線條不漂移。
 */
export interface DrawingSet {
  schema_version: 1;
  symbol: string;
  /**
   * v1 只有日K；分K（M3）時間格式另行升版
   */
  interval: "1d";
  updated_at?: string;
  /**
   * @maxItems 500
   */
  items: DrawingItem[];
}
/**
 * /api/v2/user/layouts[/{id}]
 * 版面：週期、復權模式與指標組合；indicators[].id 必須存在於 contracts/indicators.json（伺服器 422）。
 */
export interface Layout {
  schema_version: 1;
  id: string;
  name: string;
  /**
   * 日／週／月；週月由前端依 fixtures/resample 的規則重採樣
   */
  interval: "1d" | "1w" | "1mo";
  adjust: "none" | "forward";
  /**
   * @maxItems 20
   */
  indicators: {
    id: string;
    params: {
      [k: string]: unknown;
    };
    visible?: boolean;
    style?: {
      [k: string]: string;
    };
  }[];
  updated_at: string;
}
/**
 * GET /api/v2/user/layouts
 * 清單回應；依 updated_at 新到舊。沒有資料時為空陣列。
 */
export interface LayoutListResponse {
  layouts: Layout[];
}
/**
 * /api/v2/user/watchlists[/{id}]
 * 自選股；PUT 本體與 GET 單筆相同。
 */
export interface Watchlist {
  id: string;
  name: string;
  /**
   * @maxItems 500
   */
  symbols: StockSymbol[];
  updated_at: string;
}
/**
 * GET /api/v2/user/watchlists
 * 清單回應；依 updated_at 新到舊。沒有資料時為空陣列。
 */
export interface WatchlistListResponse {
  watchlists: Watchlist[];
}
