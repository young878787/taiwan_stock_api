/** 交易明細的取得、篩選、排序與匯出（無 DOM）。 */
import type { ChartMarker } from "../../chart";
import type { ApiClient } from "../../data";
import type { Cell } from "../download";
import { exitLabel, percent, price, type Trade } from "../format";

export type TradesApi = Pick<ApiClient, "getBacktestTrades">;

const PAGE = 5000;
/** 畫面最多載入這麼多筆；再多瀏覽器會變慢，改縮小條件或逐檔查看。 */
export const MAX_ROWS = 50_000;

/** 分頁抓完全部交易。 */
export async function loadTrades(api: TradesApi, jobId: string, signal: AbortSignal, onProgress: (loaded: number) => void): Promise<{ total: number; items: Trade[] }> {
  const items: Trade[] = [];
  for (;;) {
    const page = await api.getBacktestTrades(jobId, { offset: items.length, limit: PAGE }, signal);
    items.push(...page.items);
    onProgress(items.length);
    if (page.items.length === 0 || items.length >= Math.min(page.total, MAX_ROWS)) return { total: page.total, items };
  }
}

/** 標記帶成交價；賣點另帶報酬與出場原因。持倉中的部位沒有出場點。 */
export function markersOf(trades: readonly Trade[]): ChartMarker[] {
  return trades.flatMap((trade): ChartMarker[] => [
    { date: trade.entry_date, kind: "entry", priceRaw: trade.entry_price, label: `買 ${price(trade.entry_price)}` },
    ...(trade.exit_date !== null && trade.exit_price !== null
      ? [
          {
            date: trade.exit_date,
            kind: "exit" as const,
            priceRaw: trade.exit_price,
            label: `賣 ${price(trade.exit_price)}｜${percent(trade.net_return, true)}｜${exitLabel(trade)}`,
          },
        ]
      : []),
  ]);
}

export interface TradeFilter {
  /** 代碼或名稱的一部分。 */
  text: string;
  outcome: "" | "win" | "loss" | "open";
  reason: string;
}

export function filterTrades(trades: readonly Trade[], { text, outcome, reason }: TradeFilter): Trade[] {
  const wanted = text.trim().toUpperCase();
  return trades.filter(
    (trade) =>
      (!wanted || trade.symbol.startsWith(wanted) || trade.name.toUpperCase().includes(wanted)) &&
      (outcome === "" || (outcome === "open" ? trade.status === "open" : trade.status === "closed" && trade.net_profit_twd > 0 === (outcome === "win"))) &&
      (reason === "" || trade.exit_reason === reason),
  );
}

export type SortKey = "symbol" | "entry_date" | "exit_date" | "holding_days" | "net_profit_twd" | "net_return";
export interface Sort {
  key: SortKey;
  /** 1＝由小到大。 */
  direction: 1 | -1;
}

/** 缺值（持倉中沒有出場日）一律排最後；相同時維持原順序。 */
export function sortTrades(trades: readonly Trade[], { key, direction }: Sort): Trade[] {
  return [...trades].sort((a, b) => {
    const [left, right] = [a[key], b[key]];
    if (left === right) return 0;
    if (left === null) return 1;
    if (right === null) return -1;
    return left < right ? -direction : direction;
  });
}

const COLUMNS: [string, (trade: Trade) => Cell][] = [
  ["編號", (t) => t.id],
  ["代碼", (t) => t.symbol],
  ["名稱", (t) => t.name],
  ["狀態", (t) => (t.status === "open" ? "持倉中" : "已出場")],
  ["訊號日", (t) => t.signal_date],
  ["買進日", (t) => t.entry_date],
  ["買進價", (t) => t.entry_price],
  ["買進股數", (t) => t.entry_shares],
  ["買進金額", (t) => t.entry_amount],
  ["買進費用", (t) => t.entry_cost],
  ["賣出日", (t) => t.exit_date],
  ["賣出價", (t) => t.exit_price],
  ["賣出股數", (t) => t.exit_shares],
  ["賣出金額", (t) => t.exit_amount],
  ["賣出費用與稅", (t) => t.exit_cost],
  ["出場原因", (t) => exitLabel(t)],
  ["最後價格", (t) => t.last_price],
  ["持有交易日", (t) => t.holding_days],
  ["損益（元）", (t) => t.net_profit_twd],
  ["報酬率", (t) => t.net_return],
];

export const tradeRows = (trades: readonly Trade[]): Cell[][] => [COLUMNS.map(([title]) => title), ...trades.map((trade) => COLUMNS.map(([, value]) => value(trade)))];
