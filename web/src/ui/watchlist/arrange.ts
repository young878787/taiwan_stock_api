/** 清單畫面上的順序：標題列排序（只影響顯示、在各分組內排）、上一檔／下一檔、拖曳落點。 */
import type { QuotesResponse, Watchlist } from "../../data";
import { groupsOf, type Group, type Place } from "./edit";

export type QuoteItem = QuotesResponse["quotes"][number];
export type Quotes = ReadonlyMap<string, QuoteItem>;
export type SortKey = "symbol" | "close" | "change" | "change_pct" | "volume_shares";
export interface Sort {
  key: SortKey;
  descending: boolean;
}

/** 重播時（asOf 有值）晚於截止日的行情不得顯示。 */
export const visibleQuote = <T extends QuoteItem>(quote: T | undefined, asOf: string | null): T | null =>
  quote === undefined || (asOf !== null && quote.date > asOf) ? null : quote;

/** 標題列三態：數字由大到小、代碼由小到大開始，再點反向，第三次回到自訂順序。 */
export function nextSort(current: Sort | null, key: SortKey): Sort | null {
  const first = key !== "symbol";
  if (current?.key !== key) return { key, descending: first };
  return current.descending === first ? { key, descending: !first } : null;
}

/** 缺值不論升降都排最後；同值維持自訂順序。 */
export function arrange(list: Watchlist, sort: Sort | null, quotes: Quotes, asOf: string | null): Group[] {
  const groups = groupsOf(list);
  if (!sort) return groups;
  const sign = sort.descending ? -1 : 1;
  const value = (code: string) => {
    const quote = visibleQuote(quotes.get(code), asOf);
    return sort.key === "symbol" || !quote ? null : quote[sort.key];
  };
  const compare = (a: string, b: string): number => {
    if (sort.key === "symbol") return sign * a.localeCompare(b, "en");
    const [x, y] = [value(a), value(b)];
    if (x === null || y === null) return Number(x === null) - Number(y === null);
    return sign * (x - y);
  };
  return groups.map((g) => ({ ...g, symbols: [...g.symbols].sort(compare) }));
}

/** 目前標的的上一檔／下一檔；略過收合的分組，頭尾相接。目前標的不在畫面上時從頭（或尾）開始。 */
export function neighbour(groups: readonly Group[], symbol: string, delta: -1 | 1): string | null {
  const order = groups.flatMap((g) => (g.collapsed ? [] : g.symbols));
  const at = order.indexOf(symbol);
  if (at < 0) return order.at(delta > 0 ? 0 : -1) ?? null;
  return order[(at + delta + order.length) % order.length] ?? null;
}

/** 拖曳時量到的一列；symbol 為 null 是分組標題。 */
export interface Box {
  section: string | null;
  symbol: string | null;
  top: number;
  bottom: number;
}

/** 指標高度 → 落點與插入線位置。boxes 依畫面由上而下。 */
export function dropAt(boxes: readonly Box[], y: number): (Place & { line: number }) | null {
  const index = boxes.findIndex((box) => y < box.bottom);
  const at = index < 0 ? boxes.length - 1 : index;
  const box = boxes[at];
  if (!box) return null;
  const next = boxes[at + 1];
  const after = next?.symbol != null && next.section === box.section ? next.symbol : null;
  const upper = y < (box.top + box.bottom) / 2;
  if (!upper) return { section: box.section, before: after, line: box.bottom };
  if (box.symbol !== null) return { section: box.section, before: box.symbol, line: box.top };
  // 標題的上半部屬於前一組的尾端
  return { section: boxes[at - 1]?.section ?? null, before: null, line: box.top };
}
