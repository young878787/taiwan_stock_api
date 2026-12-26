// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { StrategySpec } from "./backtest";
import type { DataVersion, IsoDate } from "./market";

/**
 * prior＝早於當日；close＝當日收盤；evening＝當日傍晚以後才公布，最早次日成交
 */
export type FieldAvailability = "prior" | "close" | "evening";
export type SpecPath = string;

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
    spec: StrategySpec;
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
   * 這個帳號第幾次查看這段保留期：同一個宇宙、保留期重疊、仍保存的最佳化紀錄都算；0＝沒有保留期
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
 * 參數最佳化請求（OptimizeSpec v1）
 * POST /api/v2/optimizations 的請求本體。在 base 策略上改動 space 列出的參數，每一組都是一次完整的扣成本回測。主結論用樣本外（保留期、滾動驗證），樣本內只供對照。
 */
export interface OptimizeSpec {
  schema_version: 1;
  base: StrategySpec;
  /**
   * 要搜尋的參數；path 與 also 合起來不可重複
   *
   * @minItems 1
   * @maxItems 6
   */
  space: SearchAxis[];
  /**
   * [較小的位置, 較大的位置]：不符合的組合不執行。同一個積木內的大小關係由積木目錄決定，這裡只需要列出跨積木的
   *
   * @maxItems 16
   */
  ordered?: SpecPath[][];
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
  path: SpecPath;
  /**
   * 候選值，依序；前端把範圍與間距展開成清單
   *
   * @minItems 1
   * @maxItems 200
   */
  values: (number | string | boolean)[];
  /**
   * 同一個值要一併寫入的其他位置（例如進場與出場共用一個參數）；型別要和 path 相同。結果仍以 path 為鍵，組合數只算一個維度
   *
   * @maxItems 8
   */
  also?: SpecPath[];
}
export interface StrategyBlock {
  id: string;
  kind: "universe" | "entry" | "filter" | "ranking" | "weight" | "exit";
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
