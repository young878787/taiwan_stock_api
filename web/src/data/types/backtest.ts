// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { DataVersion, InstrumentCategory, IsoDate, NullableIsoDate, StockSymbol } from "./market";

/**
 * signal＝反向訊號；delisted＝最後一個有價日強制出場
 */
export type ExitReason = "signal" | "stop_loss" | "take_profit" | "trailing_stop" | "max_hold" | "rank_out" | "delisted";
/**
 * prior＝早於當日；close＝當日收盤；evening＝當日傍晚以後才公布，最早次日成交
 */
export type FieldAvailability = "prior" | "close" | "evening";

/**
 * POST /api/v2/backtests、/api/v2/optimizations（202 或 200）與 GET /api/v2/backtests/{job_id}
 * 200＝相同設定、相同 data_version 已有結果，直接回既有工作。legacy＝第一版的紀錄：沒有 result，spec 已轉成 v2，可用新引擎重跑。取消的最佳化若已完成部分組合，result 仍有內容。
 */
export interface BacktestJobV2 {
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
  spec: StrategySpecV2 | OptimizeSpec;
  error: {
    error_type: string;
    message: string;
  } | null;
  result: BacktestResultV2 | OptimizeResult | null;
}
/**
 * 回測 StrategySpec v2（五種積木、投組、只做多）
 * POST /api/v2/backtests 的請求本體。積木 id 與參數以 contracts/strategy_blocks.json 為準，由伺服器檢查（不符回 422）；欄位的可得時點決定最早能成交的時點，選太早也回 422。固定口徑：訊號與報酬用向後復權含息價，成交價、股數與手續費用原始價；基準為 TAIEX 報酬指數（含息）；策略觸發就成交，不模擬漲跌停與單量。
 */
export interface StrategySpecV2 {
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
   * 任一成立就賣；同一種積木只能出現一次
   *
   * @maxItems 8
   */
  exits?: BlockCall[];
  portfolio?: {
    /**
     * 最多同時持有幾檔；每檔金額＝成交當時權益 ÷ 這個數字
     */
    max_positions?: number;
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
 * 參數最佳化請求（OptimizeSpec v1）
 * POST /api/v2/optimizations 的請求本體。在 base 策略上改動 space 列出的參數，每一組都是一次完整的扣成本回測。主結論用樣本外（保留期、滾動驗證），樣本內只供對照。
 */
export interface OptimizeSpec {
  schema_version: 1;
  base: StrategySpecV2;
  /**
   * 要搜尋的參數；path 不可重複
   *
   * @minItems 1
   * @maxItems 6
   */
  space: SearchAxis[];
  /**
   * grid＝全部組合（超過 max_trials 會被拒絕）；random＝依 seed 不重複抽樣
   */
  method?: "grid" | "random";
  max_trials?: number;
  seed?: number;
  objective?: "sharpe" | "annual_return" | "calmar" | "sortino" | "profit_factor";
  constraints?: {
    /**
     * 訓練期完整交易筆數低於此數的組合不列入最佳
     */
    min_trades?: number;
    max_drawdown?: number | null;
  };
  validation?: {
    /**
     * 最後幾年不參與搜尋；0＝不保留（結果會標註沒有樣本外驗證）
     */
    holdout_years?: number;
    /**
     * 用前 train_years 年選參數、測後 test_years 年，逐段往後推
     */
    walk_forward?: boolean;
    train_years?: number;
    test_years?: number;
  };
}
/**
 * path 例：entry.fast、filters.0.days、ranking.n、exits.1.pct、universe.n、portfolio.max_positions
 */
export interface SearchAxis {
  path: string;
  /**
   * 候選值，依序；前端把範圍與間距展開成清單
   *
   * @minItems 1
   * @maxItems 200
   */
  values: (number | string | boolean)[];
}
/**
 * 回測結果 v2
 * GET /api/v2/backtests/{job_id} 在 kind=backtest、state=done 時的 result。金額單位為元，所有數字都已扣成本。交易明細另見 api/backtest_trades。
 */
export interface BacktestResultV2 {
  schema_version: 2;
  data_version: DataVersion;
  /**
   * 正規化 StrategySpec（補預設值、鍵排序、去掉 name）的 sha256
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
 * 參數最佳化結果
 * kind=optimization、state=done（或取消前已完成部分組合）時的 result。主結論看 holdout 與 walk_forward；trials 是樣本內。
 */
export interface OptimizeResult {
  schema_version: 1;
  data_version: DataVersion;
  spec_hash: string;
  objective: "sharpe" | "annual_return" | "calmar" | "sortino" | "profit_factor";
  /**
   * 取消時只完成部分組合
   */
  partial: boolean;
  planned: number;
  /**
   * 試了幾組
   */
  completed: number;
  /**
   * 參數互相矛盾而沒跑的組合
   */
  invalid: number;
  periods: {
    search: {
      start: IsoDate;
      end: IsoDate;
    };
    holdout: {
      start: IsoDate;
      end: IsoDate;
    } | null;
  };
  axes: {
    path: string;
    title: string;
    unit: string | null;
    values: (number | string | boolean)[];
  }[];
  /**
   * 樣本內，依目標由好到壞；不合條件者排後面
   */
  trials: {
    rank: number;
    /**
     * path → 值
     */
    params: {
      [k: string]: number | string | boolean;
    };
    objective: number | null;
    /**
     * 符合條件（最少交易筆數、最大 MDD）
     */
    eligible: boolean;
    metrics: TrialMetrics;
  }[];
  best: {
    /**
     * path → 值
     */
    params: {
      [k: string]: number | string | boolean;
    };
    spec: StrategySpecV2;
    in_sample: TrialMetrics;
    holdout: TrialMetrics | null;
    /**
     * 保留期大盤年化
     */
    holdout_benchmark: number | null;
  } | null;
  walk_forward: {
    windows: {
      train: {
        start: IsoDate;
        end: IsoDate;
      };
      test: {
        start: IsoDate;
        end: IsoDate;
      };
      params: {
        [k: string]: number | string | boolean;
      } | null;
      train_objective: number | null;
      test_return: number;
      test_benchmark_return: number | null;
      test_closed_trades: number;
    }[];
    metrics: TrialMetrics;
    benchmark_annual_return: number | null;
    curve: {
      date: IsoDate[];
      /**
       * 起點 1.0；各段樣本外接成一條
       */
      equity: number[];
      benchmark: (number | null)[];
    };
  } | null;
  deflated_sharpe: {
    /**
     * 計入折減的組數
     */
    trials: number;
    /**
     * 最佳組合的樣本內年化 Sharpe
     */
    observed: number;
    /**
     * 純靠運氣、試這麼多組時預期會出現的最高年化 Sharpe
     */
    expected_max: number;
    /**
     * 折減後 Sharpe：真實 Sharpe 大於運氣門檻的機率
     */
    probability: number;
    /**
     * probability ≥ 0.95
     */
    significant: boolean;
  } | null;
  stability: {
    best: number;
    neighbor_median: number | null;
    neighbors: number;
    /**
     * 相鄰參數的中位數不到最佳值的一半，或為負
     */
    warning: boolean;
  } | null;
  /**
   * 這個帳號第幾次查看同一段保留期；0＝沒有保留期
   */
  holdout_views: number;
  /**
   * @minItems 1
   */
  limitations: string[];
}
export interface TrialMetrics {
  total_return: number;
  annual_return: number;
  sharpe: number | null;
  sortino: number | null;
  calmar: number | null;
  max_drawdown: number;
  profit_factor: number | null;
  closed_trades: number;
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
export interface BlockParam {
  name: string;
  title: string;
  type: "int" | "float" | "choice" | "symbols";
  default: number | string | string[] | null;
  min: number | null;
  max: number | null;
  step: number | null;
  /**
   * percent＝存小數、畫面以 % 顯示；其他原樣顯示
   */
  unit: string | null;
  choices:
    | {
        value: string;
        title: string;
      }[]
    | null;
  description: string;
}
export interface StrategyBlock {
  id: string;
  kind: "universe" | "entry" | "filter" | "ranking" | "exit";
  title: string;
  description: string;
  fields: string[];
  available: FieldAvailability;
  params: BlockParam[];
  /**
   * [a, b]：參數 a 必須小於 b
   */
  ordered: string[][];
}
/**
 * 策略積木目錄
 * 由 `python -m kstock.backtest.blocks` 依程式裡的登錄產生，不手改；前端表單、最佳化範圍與伺服器的參數檢查都以它為準。
 */
export interface StrategyCatalog {
  schema_version: 1;
  /**
   * 策略可用的資料欄位與可得時點
   */
  fields: {
    id: string;
    title: string;
    available: FieldAvailability;
    available_text: string;
    source: string;
  }[];
  executions: {
    id: "next_open" | "next_close" | "same_close";
    title: string;
    accepts: FieldAvailability[];
  }[];
  /**
   * @minItems 1
   */
  blocks: StrategyBlock[];
  /**
   * 結果頁各指標的定義
   */
  metrics: {
    id: string;
    title: string;
    definition: string;
  }[];
}
/**
 * GET /api/v2/strategies
 * 積木目錄，內容即 contracts/strategy_blocks.json。
 */
export interface StrategyCatalogResponse {
  schema_version: 1;
  /**
   * 策略可用的資料欄位與可得時點
   */
  fields: {
    id: string;
    title: string;
    available: FieldAvailability;
    available_text: string;
    source: string;
  }[];
  executions: {
    id: "next_open" | "next_close" | "same_close";
    title: string;
    accepts: FieldAvailability[];
  }[];
  /**
   * @minItems 1
   */
  blocks: StrategyBlock[];
  /**
   * 結果頁各指標的定義
   */
  metrics: {
    id: string;
    title: string;
    definition: string;
  }[];
}
