// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { DataVersion, InstrumentCategory, IsoDate, NullableIsoDate, StockSymbol } from "./market";
import type { OptimizeResult, OptimizeSpec } from "./strategy";

/**
 * signal＝反向訊號；delisted＝最後一個有價日強制出場
 */
export type ExitReason =
  | "signal"
  | "stop_loss"
  | "take_profit"
  | "trailing_stop"
  | "max_hold"
  | "rank_out"
  | "delisted"
  | "atr_stop"
  | "breakeven"
  | "profit_lock"
  | "atr_trail"
  | "stale_exit"
  | "time_exit";

/**
 * POST /api/v2/backtests、/api/v2/optimizations（202 或 200）與 GET /api/v2/backtests/{job_id}
 * 200＝相同設定、相同 data_version 已有結果，直接回既有工作。legacy＝第一版的紀錄：沒有 result，spec 已轉成 v2，可用新引擎重跑。取消的最佳化若已完成部分組合，result 仍有內容。
 */
export interface BacktestJob {
  job_id: string;
  kind: "backtest" | "optimization";
  state: "queued" | "running" | "done" | "failed" | "cancelled";
  name: string;
  legacy: boolean;
  pinned: boolean;
  submitted_at: string;
  started_at: string | null;
  finished_at: string | null;
  request_id: string | null;
  /**
   * 第一版早期的紀錄可能沒有
   */
  data_version: DataVersion | null;
  /**
   * 前面還有幾件；0＝下一件。只有 queued 才有
   */
  queue_position: number | null;
  progress: {
    done: number;
    total: number;
    label: string;
  } | null;
  spec: StrategySpec | OptimizeSpec;
  error: {
    error_type: string;
    message: string;
  } | null;
  result: BacktestResult | OptimizeResult | null;
}
/**
 * 回測 StrategySpec v2（五種積木、投組、只做多）
 * POST /api/v2/backtests 的請求本體。積木 id 與參數以 contracts/strategy_blocks.json 為準，由伺服器檢查（不符回 422）；欄位的可得時點決定最早能成交的時點，選太早也回 422。固定口徑：訊號與報酬用向後復權含息價，成交價、股數與手續費用原始價；基準為 TAIEX 報酬指數（含息）；策略觸發就成交，不模擬漲跌停與單量。
 */
export interface StrategySpec {
  schema_version: 2;
  /**
   * 給自己看的名稱；不影響結果，不計入 spec_hash
   */
  name?: string;
  universe: BlockCall;
  period: {
    start: IsoDate;
    end: IsoDate;
  };
  /**
   * 指標與訊號的週期；週、月訊號在該週期最後一個交易日收盤才成立。持倉、停損、淨值一律逐日
   */
  timeframe?: "1d" | "1w" | "1mo";
  entry: BlockCall;
  /**
   * 全部成立才買
   *
   * @maxItems 8
   */
  filters?: BlockCall[];
  /**
   * 名額不足時先買誰；null＝依代碼順序
   */
  ranking?: BlockCall | null;
  /**
   * 每檔金額的倍數，取訊號日的值：1＝平均分配的一份；沒有值或 ≤ 0 不買。null＝平均分配。沒有內建積木，只由 kbt 的策略產生
   */
  weight?: BlockCall | null;
  /**
   * 任一成立就賣；同一種積木只能出現一次
   *
   * @maxItems 12
   */
  exits?: BlockCall[];
  portfolio?: {
    /**
     * 最多同時持有幾檔；每檔金額＝成交當時權益 ÷ 這個數字
     */
    max_positions?: number;
    /**
     * 單檔買進金額（含手續費）占成交當時權益的上限；要搭配 weight。null＝不另設上限
     */
    max_weight?: number | null;
    /**
     * 非反向訊號出場後：after_reset＝進場條件要先消失過才能再買同一檔；immediate＝條件還在就能再買
     */
    reentry?: "after_reset" | "immediate";
  };
  execution?: {
    /**
     * next_open＝次日開盤；next_close＝次日收盤；same_close＝當日盤後定價（只限用價格與市值的策略）
     */
    price?: "next_open" | "next_close" | "same_close";
    /**
     * 交易單位（股）；不足 1 單位就不買並記錄
     */
    lot?: 1 | 1000;
    /**
     * 單邊滑價（基點）：買進加、賣出減
     */
    slippage_bps?: number;
    /**
     * 模擬漲跌停：成交價在漲停就不買，在跌停就順延到下一個成交時點再賣；只判定普通股
     */
    price_limits?: boolean;
  };
  cost?: {
    schedule?: "cost_schedule.json@1";
    /**
     * 手續費折數：1＝不打折、0.28＝2.8 折
     */
    commission_discount?: number;
    min_commission_twd?: number;
    /**
     * null＝依 instrument 自動判定；指定時套用到全部標的
     */
    category_override?: "stock" | "etf" | "etn" | "bond_etf" | null;
  };
  /**
   * 期初資金（元）
   */
  capital_twd?: number;
}
export interface BlockCall {
  /**
   * 積木 id
   */
  block: string;
  /**
   * 省略的參數用目錄的預設值
   */
  params?: {
    [k: string]: number | string | boolean | string[];
  };
}
/**
 * 回測結果 v2
 * GET /api/v2/backtests/{job_id} 在 kind=backtest、state=done 時的 result。金額單位為元，所有數字都已扣成本。交易明細另見 api/backtest_trades。
 */
export interface BacktestResult {
  schema_version: 2;
  data_version: DataVersion;
  /**
   * 正規化 StrategySpec（補預設值、鍵排序、去掉 name）加上計算規則版本的 sha256
   */
  spec_hash: string;
  universe: {
    label: string;
    /**
     * 期間內曾經有資格的檔數
     */
    symbols: number;
    /**
     * 實際買過的檔數
     */
    traded: number;
  };
  period: {
    start: IsoDate;
    end: IsoDate;
    bars: number;
  };
  conventions: {
    execution: "next_open" | "next_close" | "same_close";
    /**
     * unadjusted_price_return＝正本沒有任何復權事件：報酬未含息
     */
    returns: "backward_adjusted_total_return" | "unadjusted_price_return";
    benchmark: "taiex_total_return" | "unavailable";
    direction: "long_only";
    /**
     * 有沒有模擬漲跌停；舊結果沒有這一欄，一律沒有模擬
     */
    price_limits?: boolean;
  };
  costs_applied: {
    category: InstrumentCategory;
    effective_from: IsoDate;
    effective_to: NullableIsoDate;
    /**
     * 已乘折數
     */
    commission_rate: number;
    sell_tax_rate: number;
    slippage_bps: number;
    min_commission_twd: number;
    status: "enacted" | "pending_legislation";
  }[];
  capital_twd: number;
  metrics: {
    net: {
      /**
       * 期末權益 − 期初資金（元），已扣成本
       */
      net_profit_twd: number;
      /**
       * 期末權益 ÷ 期初資金 − 1
       */
      total_return: number;
      /**
       * （1＋總報酬）^（365.25 ÷ 日曆天數）− 1
       */
      annual_return: number;
      /**
       * 日報酬平均 ÷ 樣本標準差 × √252，無風險利率 0；沒有波動時為 null
       */
      sharpe: number | null;
      /**
       * 日報酬平均 ÷ 下行標準差 × √252；沒有負報酬時為 null
       */
      sortino: number | null;
      /**
       * 日報酬樣本標準差 × √252
       */
      volatility: number;
      /**
       * 逐日權益相對歷史高點的最大跌幅（正值）
       */
      max_drawdown: number;
      /**
       * 權益低於前高的最長日曆天數；期末仍未回到前高者算到期末
       */
      longest_drawdown_days: number;
      /**
       * 年化報酬 ÷ MDD；沒有回撤時為 null
       */
      calmar: number | null;
      /**
       * 平均持股市值占權益的比例
       */
      exposure: number;
      /**
       * 收盤時市值最大的一檔占權益的比例，取期間內最高的一天；2026-12 以前的結果沒有這一欄
       */
      max_position_weight?: number | null;
      /**
       * 年化換手率：買賣總額 ÷ 2 ÷ 平均權益 ÷ 年數
       */
      turnover_annual: number;
      /**
       * 手續費＋證交稅＋滑價（元）
       */
      total_cost_twd: number;
      commission_twd: number;
      tax_twd: number;
      slippage_twd: number;
    };
    benchmark: CurveMetrics | null;
    /**
     * 只有單檔回測才有：同一天以同樣成交時點買進、期末不賣出
     */
    buy_and_hold: CurveMetrics | null;
    /**
     * 年化報酬 − 大盤年化報酬
     */
    excess_annual_return: number | null;
  };
  orders: {
    /**
     * 完整交易筆數（買進到賣出算一筆）
     */
    closed_trades: number;
    /**
     * 期末仍持有的筆數
     */
    open_positions: number;
    buy_orders: number;
    sell_orders: number;
    /**
     * 現金不足沒買成的次數（同一檔連續觸發算一次）
     */
    unfilled_cash: number;
    /**
     * 分配金額不足 1 個交易單位沒買成的次數（同上）
     */
    unfilled_lot: number;
    /**
     * 漲停沒買到的次數（同上）；沒有模擬漲跌停時為 0
     */
    unfilled_limit_up?: number;
    /**
     * 因跌停而延後賣出的交易筆數；沒有模擬漲跌停時為 0
     */
    delayed_limit_down?: number;
    /**
     * 完整交易中扣成本後獲利的比例
     */
    win_rate: number | null;
    /**
     * 獲利總額 ÷ 虧損總額；沒有虧損時為 null
     */
    profit_factor: number | null;
    avg_win_twd: number | null;
    avg_loss_twd: number | null;
    avg_return: number | null;
    /**
     * 平均持有交易日數
     */
    avg_holding_days: number | null;
  };
  /**
   * 欄式、等長
   */
  curve: {
    date: IsoDate[];
    /**
     * 每日收盤後權益（元）
     */
    equity: number[];
    /**
     * TAIEX 報酬指數換算成同樣期初資金（元）
     */
    benchmark: (number | null)[];
    buy_and_hold: number[] | null;
    /**
     * 相對前高的跌幅（≤ 0）
     */
    drawdown: number[];
  };
  yearly: {
    year: number;
    /**
     * 頭尾不滿一年
     */
    partial: boolean;
    net_profit_twd: number;
    net_return: number;
    benchmark_return: number | null;
    excess_return: number | null;
    /**
     * 年內 MDD
     */
    max_drawdown: number;
    /**
     * 當年賣出的完整交易
     */
    closed_trades: number;
  }[];
  monthly: {
    year: number;
    month: number;
    net_return: number;
    benchmark_return: number | null;
  }[];
  /**
   * 各檔損益，由高到低
   */
  symbols: {
    symbol: StockSymbol;
    name: string;
    category: InstrumentCategory;
    closed_trades: number;
    open: boolean;
    /**
     * 含期末持倉的未實現損益
     */
    net_profit_twd: number;
    win_rate: number | null;
  }[];
  exit_reasons: {
    reason: ExitReason;
    count: number;
    net_profit_twd: number;
  }[];
  /**
   * 報酬以 0 計的未解釋跳動（B10），有持有的排前面
   */
  anomalies: {
    symbol: StockSymbol;
    date: IsoDate;
    prev_date: IsoDate;
    prev_close: number;
    close: number;
    /**
     * 歸零前的復權報酬
     */
    adjusted_return: number;
    reason: "limit" | "relisted";
    /**
     * 跳動當時是否持有
     */
    held: boolean;
  }[];
  /**
   * @minItems 1
   */
  limitations: string[];
}
export interface CurveMetrics {
  /**
   * 期末權益 ÷ 期初資金 − 1
   */
  total_return: number;
  /**
   * （1＋總報酬）^（365.25 ÷ 日曆天數）− 1
   */
  annual_return: number;
  /**
   * 日報酬平均 ÷ 樣本標準差 × √252，無風險利率 0；沒有波動時為 null
   */
  sharpe: number | null;
  /**
   * 日報酬平均 ÷ 下行標準差 × √252；沒有負報酬時為 null
   */
  sortino: number | null;
  /**
   * 日報酬樣本標準差 × √252
   */
  volatility: number;
  /**
   * 逐日權益相對歷史高點的最大跌幅（正值）
   */
  max_drawdown: number;
  /**
   * 權益低於前高的最長日曆天數；期末仍未回到前高者算到期末
   */
  longest_drawdown_days: number;
  /**
   * 年化報酬 ÷ MDD；沒有回撤時為 null
   */
  calmar: number | null;
}
/**
 * GET /api/v2/backtests
 * 自己的歷史紀錄，新的在前；每人保存最近 200 筆，釘選的不清除。
 */
export interface BacktestList {
  total: number;
  next_offset: number | null;
  items: {
    job_id: string;
    kind: "backtest" | "optimization";
    state: "queued" | "running" | "done" | "failed" | "cancelled";
    name: string;
    /**
     * 由設定產生的一行說明
     */
    label: string;
    legacy: boolean;
    pinned: boolean;
    submitted_at: string;
    finished_at: string | null;
    /**
     * 第一版早期的紀錄可能沒有
     */
    data_version: DataVersion | null;
    progress: {
      done: number;
      total: number;
      label: string;
    } | null;
    error: {
      error_type: string;
      message: string;
    } | null;
    period: {
      start: IsoDate;
      end: IsoDate;
    };
    /**
     * 最佳化為最佳組合的保留期數字，沒有保留期時為 null
     */
    summary: {
      net_profit_twd: number | null;
      total_return: number | null;
      annual_return: number | null;
      sharpe: number | null;
      max_drawdown: number | null;
      closed_trades: number | null;
      trials: number | null;
    } | null;
  }[];
}
/**
 * GET /api/v2/backtests/{job_id}/trades
 * 交易明細，依買進日排序。價格為原始價（已含滑價）；股利再投入與分割會讓賣出股數不等於買進股數。
 */
export interface BacktestTrades {
  job_id: string;
  total: number;
  offset: number;
  limit: number;
  items: {
    /**
     * 本次回測內的編號，自 1 起
     */
    id: number;
    symbol: StockSymbol;
    name: string;
    /**
     * open＝期末持倉中，以最後收盤計價
     */
    status: "closed" | "open";
    signal_date: IsoDate;
    entry_date: IsoDate;
    entry_price: number;
    entry_shares: number;
    /**
     * 買進價金（元，不含費用）
     */
    entry_amount: number;
    /**
     * 買進手續費（元）
     */
    entry_cost: number;
    exit_date: NullableIsoDate;
    exit_price: number | null;
    exit_shares: number | null;
    exit_amount: number | null;
    /**
     * 賣出手續費與證交稅（元）
     */
    exit_cost: number | null;
    exit_reason: ExitReason | null;
    /**
     * 賣出價；持倉中為最後收盤
     */
    last_price: number;
    /**
     * 持有交易日數
     */
    holding_days: number;
    /**
     * 扣成本後損益；持倉中為未實現
     */
    net_profit_twd: number;
    /**
     * 損益 ÷（買進價金＋費用）
     */
    net_return: number;
  }[];
}
/**
 * PATCH /api/v2/backtests/{job_id}
 * 改名稱或釘選；至少給一項。
 */
export interface BacktestUpdate {
  name?: string;
  pinned?: boolean;
}
