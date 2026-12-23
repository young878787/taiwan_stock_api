// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types
import type { DataVersion, ErrorType, JobState, Light, NullableIsoDate, TaipeiDateTime } from "./market";

/**
 * GET /api/v2/system/alerts
 * 告警（ops.sqlite3.alert），以 (rule, key) 去重。
 */
export interface AlertsResponse {
  alerts: {
    id: number;
    rule: string;
    /**
     * 去重鍵，與 rule 組成唯一
     */
    key: string;
    light: "yellow" | "red";
    state: "open" | "resolved";
    first_at: TaipeiDateTime;
    last_at: TaipeiDateTime;
    resolved_at: string | null;
    message: string;
    run_id?: string | null;
  }[];
}
/**
 * GET /api/v2/system/jobs
 * 工作執行紀錄（ops.sqlite3.job_run），新到舊。
 */
export interface JobRunsResponse {
  runs: {
    run_id: string;
    job: string;
    trade_date: NullableIsoDate;
    state: JobState;
    attempt: number;
    started_at: string | null;
    finished_at: string | null;
    error_type: ErrorType | null;
    rows?: number | null;
    message?: string | null;
    trigger?: "schedule" | "catch_up" | "chained" | "manual";
  }[];
}
/**
 * JSONL 日誌事件（D12）
 * data/logs/<category>/<category>-YYYY-MM-DD.jsonl 的一行。金鑰（FinMind token、Shioaji key/secret、webhook、Authorization）須已在 formatter 層遮罩。
 */
export interface LogEvent {
  /**
   * 省略視同 1
   */
  schema_version?: 1;
  /**
   * ISO 8601、台北時區、毫秒，例 2026-12-21T14:30:05.123+08:00
   */
  ts: string;
  level: "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL";
  category: "scheduler" | "ingest" | "quality" | "serving" | "api" | "backtest" | "shioaji" | "audit" | "alert";
  logger: string;
  /**
   * 固定的 snake_case 事件名，如 fetch_done、gate_failed
   */
  event: string;
  msg: string;
  run_id?: string | null;
  job?: string | null;
  request_id?: string | null;
  symbol?: string | null;
  trade_date?: string | null;
  source?: "twse" | "tpex" | "finmind" | "shioaji" | "yfinance" | "mis" | "fugle" | "internal" | null;
  rows?: number | null;
  duration_ms?: number | null;
  /**
   * ERROR 以上必填；未歸類的例外一律為 bug
   */
  error_type?:
    | "network"
    | "rate_limited"
    | "upstream_not_ready"
    | "holiday"
    | "upstream_schema_changed"
    | "quality_gate"
    | "data_conflict"
    | "bug"
    | null;
  /**
   * traceback 全文
   */
  exc?: string | null;
  /**
   * 現場保存的原始回應路徑（data/logs/payloads/<run_id>/...）
   */
  payload_path?: string | null;
  extra?: {
    [k: string]: unknown;
  };
}
/**
 * GET /api/v2/system/logs
 * 日誌查詢結果；每筆符合 contracts/log_event.schema.json。
 */
export interface LogsResponse {
  events: LogEvent[];
  /**
   * 超過 limit 被截斷
   */
  truncated: boolean;
}
/**
 * GET /api/v2/system/status
 * 燈號總覽（D11）；判定規則唯一來源為 kstock.obs.health，freshness 截止時間讀 contracts/jobs.json。
 */
export interface SystemStatus {
  generated_at: TaipeiDateTime;
  overall: Light;
  heartbeat_age_s: number | null;
  data_version: DataVersion | null;
  tables: {
    table: string;
    last_date: NullableIsoDate;
    lag_trading_days: number | null;
    light: Light;
  }[];
  jobs: {
    job: string;
    last_state: JobState | null;
    last_run_id: string | null;
    last_success_at: string | null;
    last_failure_at: string | null;
  }[];
  reasons: {
    rule: string;
    light: "yellow" | "red";
    detail: string;
  }[];
  disk_free_gb: number | null;
  open_alerts: number;
}
