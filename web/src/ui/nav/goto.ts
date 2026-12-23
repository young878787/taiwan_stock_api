/** 跳到日期、顯示區間的說明文字與檢查（無 DOM 依賴）。 */
import type { ChartBar, ChartInterval } from "../../chart";
import { asDaily, dayOf } from "../../chart/model/intraday";
import { bucketKey } from "../../chart/model/resample";
import { isoToDays } from "../../data";

export interface GotoContext {
  bars: readonly Pick<ChartBar, "date" | "firstDate">[];
  interval: ChartInterval;
  /** 重播中：最後一根是重播日，不是資料的尾端。 */
  replaying: boolean;
}

const isWeekend = (iso: string): boolean => [0, 6].includes(new Date(`${iso}T00:00:00Z`).getUTCDay());
const UNITS = { "1d": "", "1w": "那一週", "1mo": "那個月" } as const;

/** 超出頭尾時的說明；在範圍內為空字串。 */
function edgeNotice(wanted: string, { bars, replaying }: GotoContext): string {
  const first = dayOf(bars[0]?.firstDate ?? "");
  const last = dayOf(bars.at(-1)?.date ?? "");
  if (wanted < first) return `資料從 ${first} 開始`;
  if (wanted > last) return replaying ? `重播只到 ${last}` : `資料到 ${last}`;
  return "";
}

/** 要求的日期與實際落點不同時告訴使用者；相同時為空字串。 */
export function dateNotice(wanted: string, landed: string, context: GotoContext): string {
  // 分K 以日期找，和日 K 相同
  const interval = asDaily(context.interval);
  const edge = edgeNotice(wanted, context);
  if (edge) return edge;
  if (bucketKey(isoToDays(wanted), interval) === bucketKey(isoToDays(landed), interval)) return "";
  if (interval !== "1d") return `${wanted} ${UNITS[interval]}沒有交易，已移到 ${dayOf(landed)}`;
  // 平日沒有 K 棒可能是休市，也可能是這檔停牌，不能一律說休市
  return `${wanted} ${isWeekend(wanted) ? "休市" : "沒有交易"}，已移到 ${dayOf(landed)}`;
}

export function rangeNotice(from: string, to: string, fits: boolean, context: GotoContext): string {
  if (!fits) {
    const longer = { "15m": "，請改用小時 K 或日 K", "1h": "，請改用日 K", "4h": "，請改用日 K", "1d": "，請改用週 K 或月 K", "1w": "，請改用月 K", "1mo": "，無法完整顯示" };
    return `區間太長${longer[context.interval]}`;
  }
  return [edgeNotice(from, context), edgeNotice(to, context)].filter((text, i, all) => text && all.indexOf(text) === i).join("；");
}

/** 不能顯示的原因；可以時為空字串。 */
export const rangeProblem = (from: string, to: string): string => (from !== "" && to !== "" && from > to ? "起日要早於迄日" : "");
