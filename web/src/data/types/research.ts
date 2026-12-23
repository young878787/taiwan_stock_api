// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { DataVersion, InstrumentCategory, IsoDate, NullableIsoDate, StockSymbol } from "./market";

/**
 * 回測 StrategySpec v1（D8，模板式、只做多）
 * POST /api/v2/backtests 的請求本體。固定口徑（不開放設定，結果頁照列）：t 日收盤訊號、t+1 日生效（盤後定價收盤成交口徑）；報酬以向後復權含息價計；基準為 TAIEX 報酬指數（含息）；主數字為淨績效；成本依 contracts/cost_schedule.json 按證券類別與成交日查表。v1 只做多（direction 固定 long_only），放空列為後續版本。
 */
export type StrategySpec =
  | {
      schema_version: 1;
      template: "ema_cross";
      params: EmaCrossParams;
      /**
       * 台股代碼：4 碼股票、5–6 碼 ETF（如 00878、00679B）
       */
      symbol: string;
      start: string;
      end: string;
      direction?: "long_only";
      /**
       * v1：訊號為 1 時全額持有、0 時空手（無槓桿、無加碼）
       */
      position_size?: "all_in";
      cost?: {
        schedule?: "cost_schedule.json@1";
        /**
         * null＝依 instrument 自動判定
         */
        category_override?: "stock" | "etf" | "etn" | "bond_etf" | null;
        /**
         * 單邊滑價（基點），買賣各扣
         */
        slippage_bps?: number;
      };
      /**
       * 僅用於換算金額欄；v1 不建模最低手續費與整張限制
       */
      initial_capital_twd?: number;
    }
  | {
      schema_version: 1;
      template: "macd_cross";
      params: MacdCrossParams;
      /**
       * 台股代碼：4 碼股票、5–6 碼 ETF（如 00878、00679B）
       */
      symbol: string;
      start: string;
      end: string;
      direction?: "long_only";
      /**
       * v1：訊號為 1 時全額持有、0 時空手（無槓桿、無加碼）
       */
      position_size?: "all_in";
      cost?: {
        schedule?: "cost_schedule.json@1";
        /**
         * null＝依 instrument 自動判定
         */
        category_override?: "stock" | "etf" | "etn" | "bond_etf" | null;
        /**
         * 單邊滑價（基點），買賣各扣
         */
        slippage_bps?: number;
      };
      /**
       * 僅用於換算金額欄；v1 不建模最低手續費與整張限制
       */
      initial_capital_twd?: number;
    }
  | {
      schema_version: 1;
      template: "rsi_band";
      params: RsiBandParams;
      /**
       * 台股代碼：4 碼股票、5–6 碼 ETF（如 00878、00679B）
       */
      symbol: string;
      start: string;
      end: string;
      direction?: "long_only";
      /**
       * v1：訊號為 1 時全額持有、0 時空手（無槓桿、無加碼）
       */
      position_size?: "all_in";
      cost?: {
        schedule?: "cost_schedule.json@1";
        /**
         * null＝依 instrument 自動判定
         */
        category_override?: "stock" | "etf" | "etn" | "bond_etf" | null;
        /**
         * 單邊滑價（基點），買賣各扣
         */
        slippage_bps?: number;
      };
      /**
       * 僅用於換算金額欄；v1 不建模最低手續費與整張限制
       */
      initial_capital_twd?: number;
    }
  | {
      schema_version: 1;
      template: "breakout";
      params: BreakoutParams;
      /**
       * 台股代碼：4 碼股票、5–6 碼 ETF（如 00878、00679B）
       */
      symbol: string;
      start: string;
      end: string;
      direction?: "long_only";
      /**
       * v1：訊號為 1 時全額持有、0 時空手（無槓桿、無加碼）
       */
      position_size?: "all_in";
      cost?: {
        schedule?: "cost_schedule.json@1";
        /**
         * null＝依 instrument 自動判定
         */
        category_override?: "stock" | "etf" | "etn" | "bond_etf" | null;
        /**
         * 單邊滑價（基點），買賣各扣
         */
        slippage_bps?: number;
      };
      /**
       * 僅用於換算金額欄；v1 不建模最低手續費與整張限制
       */
      initial_capital_twd?: number;
    };
export type Period = number;

/**
 * POST /api/v2/backtests（202）與 GET /api/v2/backtests/{job_id}
 * POST 回 {job_id, state=queued}；GET 回完整狀態。spec 為 contracts/strategy_spec.schema.json。
 */
export interface BacktestJob {
  job_id: string;
  state: "queued" | "running" | "done" | "failed";
  submitted_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  request_id?: string;
  spec?: StrategySpec;
  error?: {
    error_type: string;
    message: string;
    [k: string]: unknown;
  } | null;
  result?: BacktestResult | null;
}
/**
 * EMA(fast) > EMA(slow) 時持有，否則空手；暖機期（任一為 null）空手。fast 必須小於 slow。
 */
export interface EmaCrossParams {
  fast: Period;
  slow: Period;
}
/**
 * rule=dif_above_signal：dif > signal（即 hist > 0）時持有；rule=dif_above_zero：dif > 0 時持有；暖機期空手。fast < slow 由伺服器檢查。
 */
export interface MacdCrossParams {
  fast: Period;
  slow: Period;
  signal: Period;
  rule: "dif_above_signal" | "dif_above_zero";
}
/**
 * RSI 由下往上穿越 buy_below 後進場、持有至 RSI 由下往上穿越 sell_above 出場（有狀態）；buy_below < sell_above 由伺服器檢查。
 */
export interface RsiBandParams {
  n: Period;
  buy_below: number;
  sell_above: number;
}
/**
 * 收盤價 > 前 entry_n 根（不含當根）最高收盤時進場；收盤價 < 前 exit_n 根（不含當根）最低收盤時出場（有狀態）。
 */
export interface BreakoutParams {
  entry_n: Period;
  exit_n: Period;
}
/**
 * 回測結果
 * GET /api/v2/backtests/{job_id} 在 state=done 時的 result。主數字為淨績效（metrics.net）；gross 只回答訊號有無 alpha。
 */
export interface BacktestResult {
  schema_version: 1;
  data_version: DataVersion;
  /**
   * 正規化 StrategySpec（鍵排序、補預設值）的 sha256
   */
  spec_hash: string;
  symbol: StockSymbol;
  category: InstrumentCategory;
  period: {
    start: IsoDate;
    end: IsoDate;
    bars: number;
  };
  conventions: {
    /**
     * t 日收盤訊號、t 日收盤（盤後定價）成交、t+1 起計損益
     */
    execution: "signal_t_close_effective_t1";
    /**
     * unadjusted_price_return＝正本沒有任何復權事件資料：報酬未含息、未處理減資分割，畫面不得稱為含息
     */
    returns: "backward_adjusted_total_return" | "unadjusted_price_return";
    /**
     * unavailable＝基準從缺（metrics.benchmark 為 null）；fallback 時結果頁須醒目標註
     */
    benchmark: "taiex_total_return" | "equal_weight_fallback" | "unavailable";
    direction: "long_only";
  };
  /**
   * 回測期間實際套用的成本表區段
   *
   * @minItems 1
   */
  costs_applied: {
    effective_from: IsoDate;
    effective_to: NullableIsoDate;
    commission_rate: number;
    sell_tax_rate: number;
    slippage_bps?: number;
    status: "enacted" | "pending_legislation";
  }[];
  metrics: {
    net: {
      total_return: number;
      annual_return: number;
      sharpe: number;
      max_drawdown: number;
      volatility: number;
      trade_count?: number;
      win_rate?: number | null;
      /**
       * 持倉日占比
       */
      exposure?: number | null;
    };
    gross: {
      total_return: number;
      annual_return: number;
      sharpe: number;
      max_drawdown: number;
      volatility: number;
      trade_count?: number;
      win_rate?: number | null;
      /**
       * 持倉日占比
       */
      exposure?: number | null;
    };
    /**
     * 同標的買進持有（含成本）：第一個可交易日收盤買進、損益自次日起、期末不賣出；與 net 同期間、同價格、同成本表。舊版結果沒有此欄位
     */
    buy_and_hold?: {
      total_return: number;
      annual_return: number;
      sharpe: number;
      max_drawdown: number;
      volatility: number;
      trade_count?: number;
      win_rate?: number | null;
      /**
       * 持倉日占比
       */
      exposure?: number | null;
    };
    benchmark: {
      total_return: number;
      annual_return: number;
      sharpe: number;
      max_drawdown: number;
      volatility: number;
      trade_count?: number;
      win_rate?: number | null;
      /**
       * 持倉日占比
       */
      exposure?: number | null;
    } | null;
    /**
     * 淨年化 − 基準年化（主要結論數字）
     */
    excess_annual_return_net?: number | null;
  };
  /**
   * 起點為 1.0 的淨值序列（欄式、等長）
   */
  equity: {
    date: IsoDate[];
    net: number[];
    gross: number[];
    /**
     * 同標的買進持有的淨值；舊版結果沒有此欄位
     */
    buy_and_hold?: number[];
    benchmark: (number | null)[];
  };
  trades: {
    entry_date: IsoDate;
    /**
     * 原始價（盤後定價＝訊號日收盤）
     */
    entry_price_raw: number;
    exit_date: NullableIsoDate;
    exit_price_raw: number | null;
    /**
     * 持有交易日數
     */
    holding_days: number;
    return_gross: number;
    return_net: number;
    /**
     * open＝樣本結束仍持倉，以最後收盤標記、不計出場成本
     */
    status: "closed" | "open";
  }[];
  /**
   * 固定附：漲跌停無法成交、最低手續費 20 元、整張與流動性衝擊未建模；pending_legislation 成本區段亦須列出
   *
   * @minItems 1
   */
  limitations: string[];
}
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
/**
 * GET /api/v2/strategies
 * 可用模板：id、名稱、說明與參數 JSON Schema（取自 contracts/strategy_spec.schema.json 的 $defs），前端據此產生表單。
 */
export interface StrategiesResponse {
  schema_version: 1;
  templates: {
    id: "ema_cross" | "macd_cross" | "rsi_band" | "breakout";
    title: string;
    description: string;
    params_schema: {
      [k: string]: unknown;
    };
  }[];
}
