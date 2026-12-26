/** 顯示用格式：數字一律帶單位；沒有值時顯示「—」。 */
import type { BacktestResult, BacktestTrades, ExitReason, StrategyCatalog } from "../data";

export const EMPTY = "—";
type Maybe = number | null | undefined;

const missing = (value: Maybe): value is null | undefined => value === null || value === undefined;

export function percent(value: Maybe, signed = false, digits = 2): string {
  if (missing(value)) return EMPTY;
  const text = Math.abs(value * 100).toFixed(digits);
  if (Number(text) === 0) return `${text}%`;
  return `${value < 0 ? "-" : signed ? "+" : ""}${Number(text).toLocaleString("en-US", { minimumFractionDigits: digits })}%`;
}

export function percentagePoints(value: Maybe): string {
  return missing(value) ? EMPTY : `${percent(value, true).slice(0, -1)} 個百分點`;
}

/** 費率：保留到小數 4 位、去掉多餘的 0（0.1425%、0.3%）。 */
export const rate = (value: number): string => `${Number((value * 100).toFixed(4))}%`;

/** 成交價保留到小數 4 位：含滑價的價格不一定落在檔位上。 */
export const price = (value: Maybe): string =>
  missing(value) ? EMPTY : value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 });

export const count = (value: Maybe, unit = ""): string => (missing(value) ? EMPTY : `${Math.round(value).toLocaleString("en-US")}${unit && ` ${unit}`}`);

export const decimal = (value: Maybe): string => (missing(value) ? EMPTY : value.toFixed(2));

export function twd(value: Maybe, signed = false): string {
  if (missing(value)) return EMPTY;
  const rounded = Math.round(value);
  return `${signed && rounded > 0 ? "+" : ""}${(rounded === 0 ? 0 : rounded).toLocaleString("en-US")} 元`;
}

/** 座標軸用的短金額：1,200 萬、1.5 億。 */
export function shortTwd(value: number): string {
  const size = Math.abs(value);
  const [unit, scale] = size >= 1e8 ? ["億", 1e8] : size >= 1e4 ? ["萬", 1e4] : ["元", 1];
  return `${Number((value / scale).toFixed(2)).toLocaleString("en-US")} ${unit}`;
}

/** 台股慣例：正紅負綠；零與缺值不上色。 */
export const tone = (value: Maybe): string => (!value ? "" : value > 0 ? "bt-up" : "bt-down");

export const CATEGORY_LABELS: Record<BacktestResult["costs_applied"][number]["category"], string> = {
  stock: "股票",
  etf: "ETF",
  etn: "ETN",
  bond_etf: "債券 ETF",
};

export const EXIT_LABELS: Record<ExitReason, string> = {
  signal: "反向訊號",
  stop_loss: "停損",
  take_profit: "停利",
  trailing_stop: "移動停損",
  max_hold: "持有到期",
  rank_out: "跌出排名",
  delisted: "下市出場",
  atr_stop: "ATR 停損",
  breakeven: "保本出場",
  profit_lock: "鎖利",
  atr_trail: "ATR 移動停損",
  stale_exit: "久抱保本",
  time_exit: "時間停損",
};

export type Trade = BacktestTrades["items"][number];
export const exitLabel = (trade: Trade): string => (trade.exit_reason ? EXIT_LABELS[trade.exit_reason] : "持倉中");

export const TIMEFRAMES = { "1d": "日", "1w": "週", "1mo": "月" } as const;

export const BENCHMARK_LABEL = "大盤（TAIEX 報酬指數）";
export const HELD_LABEL = "買進持有（同標的）";

/** 報酬用的價格口徑；沒有任何復權事件資料時不得稱為含息。 */
export const RETURN_BASIS: Record<BacktestResult["conventions"]["returns"], string> = {
  backward_adjusted_total_return: "向後復權含息價",
  unadjusted_price_return: "原始價（沒有復權事件資料，未含息、未處理減資分割）",
};

/** 指標的定義以積木目錄為準，和伺服器的算法同一份。 */
export const definition = (catalog: StrategyCatalog, id: string): string => catalog.metrics.find((m) => m.id === id)?.definition ?? "";

export const dateTime = (text: string): string => text.slice(0, 16).replace("T", " ");
