// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types

/**
 * 分K 的時間鍵：台北時間、K 棒開始時刻，例 2026-12-23T09:15
 */
export type BarTime = string;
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
export type NullableIsoDate = string | null;
export type JobState = "scheduled" | "running" | "success" | "skipped_holiday" | "retry_wait" | "failed" | "quarantined";
export type Light = "green" | "yellow" | "red";
export type TaipeiDateTime = string;
/**
 * 上市／上櫃／興櫃
 */
export type Market = "TSE" | "OTC" | "EMG";
/**
 * GET /api/v2/query/chips
 * 跨標的籌碼（欄式，每個位置是一列）。欄名同 chips_json，一律為股。排序值相同時依代碼、日期；空值排最後。
 */
export type QueryChipsResponse =
  | {
      schema_version: 1;
      kind: "institutional";
      data_version: DataVersion;
      columns: {
        symbol: StockSymbol[];
        date: IsoDate[];
        foreign_buy: (number | null)[];
        foreign_sell: (number | null)[];
        investment_trust_buy: (number | null)[];
        investment_trust_sell: (number | null)[];
        dealer_buy: (number | null)[];
        dealer_sell: (number | null)[];
      };
      /**
       * 帶回 cursor 取下一頁；null 表示沒有了
       */
      next_cursor: string | null;
    }
  | {
      schema_version: 1;
      kind: "margin";
      data_version: DataVersion;
      columns: {
        symbol: StockSymbol[];
        date: IsoDate[];
        margin_balance: (number | null)[];
        margin_buy: (number | null)[];
        margin_sell: (number | null)[];
        short_balance: (number | null)[];
        short_sell: (number | null)[];
        short_cover: (number | null)[];
      };
      /**
       * 帶回 cursor 取下一頁；null 表示沒有了
       */
      next_cursor: string | null;
    };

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
 * GET /api/v2/bars/{symbol}/intraday?start&end
 * 15 分K（欄式，原始價，時間升冪）。1 小時（整點起算）與 4 小時（09:00–13:00、13:00–13:30）由前端合成；13:30 收盤撮合併入最後一根。沒有成交或沒有收錄的時段沒有列。只供看盤，不得用於回測。
 */
export interface IntradayBarsResponse {
  schema_version: 1;
  symbol: StockSymbol;
  interval: "15m";
  data_version: DataVersion;
  live_date: NullableIsoDate;
  columns: {
    time: BarTime[];
    open: number[];
    high: number[];
    low: number[];
    close: number[];
    volume_shares: number[];
    /**
     * false＝這根期間行情有缺漏，高低量可能不足
     */
    complete: boolean[];
  };
}
/**
 * POST /api/v2/live/focus
 * 回報這個頁面正在看哪一檔，以及畫面上的自選清單：只有被回報的標的才會向來源查詢。頁面可見時每 30 秒重報一次，90 秒沒有重報視為離開；每次回報整份取代上一次的內容。
 */
export interface LiveFocusRequest {
  client_id: string;
  symbol: StockSymbol;
  /**
   * 使用中的自選清單；成員由伺服器依登入者讀取，每輪利用剩餘名額輪流查詢。省略、不存在或不是自己的清單時，只查焦點
   */
  watchlist_id?: string;
}
/**
 * GET /api/v2/live/quotes、POST /api/v2/live/focus 的回應，與 SSE `quote` 事件的 data
 * 盤中行情。REST 回應含要求的代碼中今天有行情的；SSE 事件只含有變動的代碼，沒有變動時 quotes 為空、只更新 status 與 covered。
 */
export interface LiveQuotesResponse {
  schema_version: 1;
  status: {
    /**
     * off＝未啟用、closed＝非盤中、live＝即時、delayed＝延遲、down＝中斷
     */
    state: "off" | "closed" | "live" | "delayed" | "down";
    /**
     * down 的原因：連續失敗暫停中、到每日請求上限、快照太舊、還沒拿到第一份快照
     */
    reason: "failures" | "daily_limit" | "stale" | "starting" | null;
    /**
     * 最近一份快照的時間（來源時間，不是收到的時間）
     */
    as_of: TaipeiDateTime | null;
    /**
     * 送出當下距 as_of 的秒數
     */
    delay_s: number | null;
  };
  /**
   * @maxItems 100
   */
  quotes: {
    symbol: StockSymbol;
    date: IsoDate;
    time: TaipeiDateTime;
    open: number | null;
    high: number | null;
    low: number | null;
    close: number | null;
    /**
     * 漲跌基準：來源的昨收；除權息當天為參考價
     */
    base: number | null;
    /**
     * 庫內前一個交易日的官方收盤；庫內沒有前一交易日的資料時為 null。與 base 不同代表今天除權息
     */
    prev_close: number | null;
    /**
     * 當日累計，股
     */
    volume_shares: number;
    /**
     * 目前這根 15 分K；今天還沒有成交價為 null
     */
    bar: {
      time: BarTime;
      open: number;
      high: number;
      low: number;
      close: number;
      volume_shares: number;
      complete: boolean;
    } | null;
  }[];
  /**
   * 代碼 → 這一檔的行情已確認到哪個時刻（來源時間）。status 說的是整個服務，這裡才是個別標的的新鮮度；quotes[].time 是最近一次變動，沒有成交時會停住，不代表斷線。SSE 事件列出這一輪查到的全部代碼，含沒有變動的
   */
  covered?: {
    [k: string]: TaipeiDateTime;
  };
}
/**
 * GET /api/v2/query/bars
 * 跨標的日K（欄式，每個位置是一列）。原始價，未復權；量為股、金額為元，缺值為 null。排序值相同時依代碼、日期；空值排最後。
 */
export interface QueryBarsResponse {
  schema_version: 1;
  data_version: DataVersion;
  columns: {
    symbol: StockSymbol[];
    market: (Market | null)[];
    date: IsoDate[];
    open: (number | null)[];
    high: (number | null)[];
    low: (number | null)[];
    close: (number | null)[];
    volume_shares: (number | null)[];
    turnover_twd: (number | null)[];
  };
  /**
   * 帶回 cursor 取下一頁；null 表示沒有了
   */
  next_cursor: string | null;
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
