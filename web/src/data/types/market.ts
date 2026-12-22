// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types

export type StockSymbol = string;
/**
 * 資料版本＝正本最後資料日 + 正本雜湊前 8 碼，例 2026-12-18+3f2a9c1d
 */
export type DataVersion = string;
export type IsoDate = string;
/**
 * GET /api/v2/chips/{symbol}
 * 籌碼副圖（欄式）。欄名與單位同 Normalized Schema（institutional／margin 表），一律為股；顯示時才換算張。
 */
export type ChipsResponse =
  | {
      schema_version: 1;
      symbol: StockSymbol;
      kind: "institutional";
      data_version: DataVersion;
      columns: {
        date: IsoDate[];
        foreign_buy: (number | null)[];
        foreign_sell: (number | null)[];
        investment_trust_buy: (number | null)[];
        investment_trust_sell: (number | null)[];
        dealer_buy: (number | null)[];
        dealer_sell: (number | null)[];
      };
    }
  | {
      schema_version: 1;
      symbol: StockSymbol;
      kind: "margin";
      data_version: DataVersion;
      columns: {
        date: IsoDate[];
        margin_balance: (number | null)[];
        margin_buy: (number | null)[];
        margin_sell: (number | null)[];
        short_balance: (number | null)[];
        short_sell: (number | null)[];
        short_cover: (number | null)[];
      };
    };
export type ErrorType =
  "network" | "rate_limited" | "upstream_not_ready" | "holiday" | "upstream_schema_changed" | "quality_gate" | "data_conflict" | "bug";
export type Ident = string;
/**
 * 成本類別（contracts/cost_schedule.json classification）
 */
export type InstrumentCategory = "stock" | "etf" | "etn" | "bond_etf";
export type JobState = "scheduled" | "running" | "success" | "skipped_holiday" | "retry_wait" | "failed" | "quarantined";
export type Light = "green" | "yellow" | "red";
/**
 * 上市／上櫃／興櫃
 */
export type Market = "TSE" | "OTC" | "EMG";
export type NullableIsoDate = string | null;
export type TaipeiDateTime = string;

/**
 * GET /api/v2/bars/{symbol}?format=json
 * 任意區間日K（欄式）。價格缺值為 null；量為股、金額為元。adjust=forward 時價格已乘前復權因子（不再是 0.01 整數倍）。
 */
export interface BarsResponse {
  schema_version: 1;
  symbol: StockSymbol;
  interval: "1d";
  adjust: "none" | "forward";
  data_version: DataVersion;
  columns: {
    date: IsoDate[];
    open: (number | null)[];
    high: (number | null)[];
    low: (number | null)[];
    close: (number | null)[];
    volume_shares: (number | null)[];
    turnover_twd: (number | null)[];
  };
}
/**
 * 錯誤回應
 * 沿用 v1 的 {detail}；422 驗證錯誤時 detail 可為陣列（FastAPI 預設格式）。
 */
export interface ErrorBody {
  detail: string | unknown[];
  request_id?: string;
  [k: string]: unknown;
}
export interface Indicator {
  id: Ident;
  name: string;
  /**
   * 圖例用的短名
   */
  short_name?: string;
  category?: "trend" | "momentum" | "volatility" | "volume";
  /**
   * 一行說明
   */
  summary?: string;
  /**
   * 搜尋用的別名
   */
  keywords?: string[];
  pane: "main" | "sub" | "volume";
  /**
   * @minItems 1
   */
  inputs: ("source" | "open" | "high" | "low" | "close" | "volume_shares")[];
  params: Param[];
  constraints?: string[];
  /**
   * @minItems 1
   */
  outputs: {
    name: Ident;
    /**
     * 中文欄名
     */
    label?: string;
  }[];
  warmup: {
    [k: string]: string;
  };
  formula: string;
}
export interface Param {
  name: Ident;
  type: "integer" | "number" | "enum";
  default: number | string;
  min?: number;
  max?: number;
  /**
   * @minItems 1
   */
  values?: string[];
  /**
   * 中文欄名
   */
  label?: string;
}
/**
 * 指標目錄（D6）
 * GET /api/v2/indicators 原樣回傳此檔；前端依此產生參數面板。id 唯一、warmup 鍵與 outputs 一致、default 落在 min/max 內，由 tests/contracts 另行檢查。
 */
export interface IndicatorCatalog {
  schema_version: 1;
  tolerance: {
    abs_or_rel: number;
    rule: string;
  };
  conventions: string[];
  /**
   * @minItems 1
   */
  indicators: Indicator[];
}
/**
 * POST /api/v2/indicators/compute（請求）
 * id 與 params 依 contracts/indicators.json；未給的參數用目錄預設值，超出 min/max 回 422。
 */
export interface IndicatorComputeRequest {
  symbol: StockSymbol;
  start?: IsoDate;
  end?: IsoDate;
  adjust?: "none" | "forward";
  /**
   * @minItems 1
   * @maxItems 20
   */
  indicators: {
    id: string;
    params: {
      [k: string]: unknown;
    };
  }[];
}
/**
 * POST /api/v2/indicators/compute（回應）
 * outputs 各陣列與 date 等長；暖機期為 null。計算以全部歷史進行後再裁切到 start..end（裁切不影響暖機）。
 */
export interface IndicatorComputeResponse {
  schema_version: 1;
  symbol: StockSymbol;
  adjust: "none" | "forward";
  data_version: DataVersion;
  date: IsoDate[];
  results: {
    id: string;
    params: {
      [k: string]: unknown;
    };
    outputs: {
      [k: string]: (number | null)[];
    };
  }[];
}
/**
 * GET /api/v2/quotes?symbols=2330,2317
 * 多檔最後交易日行情（收盤口徑，非盤中報價）。symbols 以逗號分隔、最多 500 檔（同自選清單上限），重複者只算一次；quotes 依要求順序。計算規則見 contracts/tools/quotes_ref.py，樣本 contracts/fixtures/quotes/。
 */
export interface QuotesResponse {
  schema_version: 1;
  data_version: DataVersion;
  /**
   * @maxItems 500
   */
  quotes: {
    symbol: StockSymbol;
    date: IsoDate;
    /**
     * 原始價，元；當日無成交為 null
     */
    close: number | null;
    /**
     * 漲跌基準：前一個有成交的收盤；期間有除權息時為參考價；首日上市為 null
     */
    base: number | null;
    /**
     * close − base，元
     */
    change: number | null;
    /**
     * change ÷ base × 100，%
     */
    change_pct: number | null;
    /**
     * 股
     */
    volume_shares: number | null;
    /**
     * 該日之前 30 個交易日的平均成交量（不含當日），股；不足 30 日或有缺值為 null
     */
    avg_volume_30d_shares: number | null;
    /**
     * base 取自除權息參考價
     */
    ex_dividend: boolean;
    /**
     * 成交量仍是暫值
     */
    provisional: boolean;
  }[];
  /**
   * 沒有行情的代碼（查無此檔，或服務層沒有可讀的日K）；不影響其他檔
   *
   * @maxItems 500
   */
  missing: StockSymbol[];
}
/**
 * GET /api/v2/symbols
 * 全部標的清單（含已下市，供搜尋與回測宇宙）。URL 固定，以 ETag 驗證是否更新（設計文件 §6.1）。
 */
export interface SymbolListResponse {
  schema_version: 1;
  data_version: DataVersion;
  symbols: {
    symbol: StockSymbol;
    name: string;
    market: Market;
    category: InstrumentCategory;
    industry: string | null;
    list_date: NullableIsoDate;
    delist_date: NullableIsoDate;
    status: "active" | "delisted" | "suspended";
  }[];
}
/**
 * GET /api/v2/symbols/{symbol}/meta
 * 分塊位置、復權事件與基本資料（ETag）。前端：meta → tail（先畫）→ hist（背景補）。復權事件定義見 contracts/tools/adjust_ref.py；分塊只放原始價。
 */
export interface SymbolMeta {
  schema_version: 1;
  symbol: StockSymbol;
  name: string;
  market: Market;
  category: InstrumentCategory;
  industry?: string | null;
  list_date?: NullableIsoDate;
  delist_date?: NullableIsoDate;
  /**
   * 升降單位表：股票六級制、ETF／ETN／受益證券二級制（tw-market-quant）
   */
  tick_rule: "stock" | "etf";
  last_date: NullableIsoDate;
  provisional_volume_date: NullableIsoDate;
  data_version: DataVersion;
  /**
   * @maxItems 2
   */
  chunks: {
    /**
     * tail＝去年 1/1 至今（每日重建）；hist＝更早全部
     */
    part: "tail" | "hist";
    url: string;
    rows: number;
    first_date: NullableIsoDate;
    last_date: NullableIsoDate;
    sha256: string;
    bytes: number;
  }[];
  adjust_events: {
    ex_date: IsoDate;
    prev_close: number;
    ref_price: number;
    kind: "cash_dividend" | "stock_dividend" | "cash_and_stock" | "capital_reduction" | "split" | "other";
  }[];
}
