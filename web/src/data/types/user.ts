// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { StockSymbol } from "./market";

/**
 * GET /api/v2/user/events 的 drawings 事件（SSE data）
 * text/event-stream；每 25 秒一則註解心跳。事件只通知「哪一檔改到第幾版」，內容由前端以 since_rev 取增量；重連後也要取一次，斷線期間的事件不補送。
 */
export interface DrawingEvent {
  symbol: StockSymbol;
  rev: number;
  /**
   * 造成改動的分頁；整組覆寫或刪除時為 null
   */
  client_id: string | null;
}
export interface DrawingItem {
  id: string;
  tool:
    | "trend_line"
    | "ray"
    | "horizontal_line"
    | "horizontal_ray"
    | "vertical_line"
    | "cross_line"
    | "arrow"
    | "parallel_channel"
    | "rectangle"
    | "ellipse"
    | "triangle"
    | "polyline"
    | "brush"
    | "highlighter"
    | "fib_retracement"
    | "fib_extension"
    | "fib_channel"
    | "long_position"
    | "short_position"
    | "text"
    | "callout"
    | "price_label"
    | "measure"
    | "limit_price";
  /**
   * @minItems 1
   * @maxItems 500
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
   * 圖層順序，大的在上；相同時後建立的在上
   */
  z?: number;
  /**
   * 工具專屬參數：費波系列的 levels；long/short_position 的 qty_lots（張，1 張 = 1000 股）；線與通道的左右延伸、通道中線
   */
  params?: {
    /**
     * @minItems 1
     * @maxItems 20
     */
    levels?: number[];
    qty_lots?: number;
    extend_left?: boolean;
    extend_right?: boolean;
    middle_line?: boolean;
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
   * 在分K 上畫的錨點：當日時刻（台北，K 棒開始）。日週月K 忽略它；省略＝日K 上畫的，分K 畫在當日第一根
   */
  clock?: string;
  /**
   * 原始價（元，未復權）
   */
  price_raw: number;
  /**
   * 相對該日 K 棒中心的位移（單位：日K 一根的寬度）；手繪工具用，省略＝0
   */
  offset?: number;
}
export interface DrawingStyle {
  color?: string;
  width?: number;
  dash?: "solid" | "dashed" | "dotted";
  /**
   * 填色；末兩碼為透明度
   */
  fill?: string;
  font_size?: number;
}
export interface DrawingOp {
  op_id: string;
  type: "put" | "delete";
  item?: DrawingItem;
  /**
   * delete 必填
   */
  id?: string;
  /**
   * 前端編輯這條線時所知的版本號；線在此之後被改過即為衝突
   */
  base_rev: number;
}
export interface DrawingOpResult {
  op_id: string;
  id: string;
  status: "applied" | "duplicate" | "conflict";
  /**
   * 這條線目前的版本號；之後編輯以此為 base_rev
   */
  rev: number;
  item?: DrawingItem;
}
/**
 * POST /api/v2/user/drawings/{symbol}/ops 請求
 * 逐條寫入。同一請求內每條線最多一個操作；op_id 由前端產生，重送同一個 op_id 不會重複套用。
 */
export interface DrawingOpsRequest {
  /**
   * 分頁識別；事件會帶回，讓發送端略過自己的改動
   */
  client_id: string;
  /**
   * @minItems 1
   * @maxItems 200
   */
  ops: DrawingOp[];
}
/**
 * POST /api/v2/user/drawings/{symbol}/ops 回應
 * results 與請求的 ops 同順序、逐條獨立：某一條衝突不影響其他條。
 */
export interface DrawingOpsResponse {
  symbol: StockSymbol;
  /**
   * 這檔目前的版本號
   */
  rev: number;
  results: DrawingOpResult[];
}
/**
 * 單一標的的線條集合 v2（D7）
 * GET/PUT /api/v2/user/drawings/{symbol} 的本體。錨點一律存原始價（price_raw）＋交易日：前復權顯示時依錨點日期的因子換算，除息後舊線條不漂移。v2（2026-12-22）：逐條同步（rev）、更多工具、非整根位置（offset）；v1 的線條內容不變即為合法的 v2 線條。
 */
export interface DrawingSet {
  schema_version: 2;
  symbol: string;
  /**
   * 只有日K；分K 的時間格式另行升版
   */
  interval: "1d";
  updated_at?: string;
  /**
   * 這份內容對應的版本號（每檔單調遞增）；回應必有，PUT 本體不需要
   */
  rev?: number;
  /**
   * 有此欄＝增量：items 只含這個版本之後改過的線、deleted 為之後刪除的 id。沒有＝全量，未列出的線一律視為不存在
   */
  since_rev?: number;
  /**
   * 增量回應專用
   */
  deleted?: string[];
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
   * 15 分／1 小時／4 小時／日／週／月；1、4 小時由 15 分K 合成，週月由前端依 fixtures/resample 的規則重採樣
   */
  interval: "15m" | "1h" | "4h" | "1d" | "1w" | "1mo";
  adjust: "none" | "forward";
  /**
   * 圖型：實心 K 棒、上漲空心 K 棒、美國線、收盤面積圖
   */
  chart_type?: "candle" | "hollow" | "ohlc" | "area";
  /**
   * 主圖價格座標；percent 以畫面最左一根收盤為 0%
   */
  price_scale?: "linear" | "log" | "percent";
  /**
   * 主圖價格軸上下顛倒
   */
  invert_scale?: boolean;
  /**
   * 籌碼副圖；kind 不可重複（伺服器 422）
   *
   * @maxItems 2
   */
  chips?: {
    /**
     * 三大法人買賣超／融資融券
     */
    kind: "institutional" | "margin";
    series: "total" | "foreign" | "investment_trust" | "dealer" | "margin_balance" | "short_balance" | "short_ratio";
    visible?: boolean;
    pane?: Pane;
  }[];
  /**
   * 圖上事件標記的開關
   */
  marks?: {
    ex_dividend?: boolean;
  };
  /**
   * 比較標的；symbol 不可重複（伺服器 422）
   *
   * @maxItems 3
   */
  compare?: {
    symbol: string;
    color: string;
    visible?: boolean;
  }[];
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
    /**
     * 預設線色的起點；省略＝清單中的位置。移除或換序時寫入，其他線才不會跟著換色
     */
    color_index?: number;
    /**
     * 輸出欄名 → 線的粗細與線型
     */
    line?: {
      [k: string]: {
        width?: number;
        dash?: "solid" | "dashed" | "dotted";
      };
    };
    pane?: Pane;
  }[];
  updated_at: string;
}
/**
 * 副圖的高度（像素）與收合；主圖上的指標不使用
 */
export interface Pane {
  height?: number;
  collapsed?: boolean;
}
/**
 * GET /api/v2/user/layouts
 * 清單回應；依建立先後。沒有資料時為空陣列。
 */
export interface LayoutListResponse {
  layouts: Layout[];
}
/**
 * /api/v2/user/watchlists[/{id}]
 * 自選股；PUT 本體與 GET 單筆相同。symbols 是成員與順序的唯一依據；sections 只替成員分組，舊資料可以沒有。
 */
export interface Watchlist {
  id: string;
  name: string;
  /**
   * @maxItems 500
   */
  symbols: StockSymbol[];
  /**
   * 可收合的分組，依陣列順序顯示在未分組的成員之後。組內順序依 symbols；列了但不在 symbols 裡的代碼忽略，同一代碼出現在多組時以第一組為準——只認得 symbols 的舊前端增刪、排序後仍一致。
   *
   * @maxItems 50
   */
  sections?: {
    id: string;
    name: string;
    collapsed?: boolean;
    /**
     * @maxItems 500
     */
    symbols: StockSymbol[];
  }[];
  updated_at: string;
}
/**
 * GET /api/v2/user/watchlists
 * 清單回應；依建立先後。沒有資料時為空陣列。
 */
export interface WatchlistListResponse {
  watchlists: Watchlist[];
}
