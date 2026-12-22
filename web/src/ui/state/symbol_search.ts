/** 標的搜尋：代碼完全相符＞代碼前綴＞名稱前綴＞名稱包含；同級上市中排在已下市之前。 */
import type { SymbolListResponse } from "../../data";

export type SymbolItem = SymbolListResponse["symbols"][number];

/** 全形轉半形、忽略大小寫、臺＝台。 */
export const normalize = (text: string): string => text.normalize("NFKC").trim().toUpperCase().replaceAll("臺", "台");

function rank(item: SymbolItem, query: string): number | null {
  const name = normalize(item.name);
  if (item.symbol === query) return 0;
  if (item.symbol.startsWith(query)) return 1;
  if (name.startsWith(query)) return 2;
  return name.includes(query) ? 3 : null;
}

export function searchSymbols(symbols: readonly SymbolItem[], query: string, limit = 20): SymbolItem[] {
  const wanted = normalize(query);
  if (wanted === "") return [];
  const delisted = (item: SymbolItem) => (item.status === "delisted" ? 1 : 0);
  return symbols
    .flatMap((item) => {
      const level = rank(item, wanted);
      return level === null ? [] : [{ item, level }];
    })
    .sort(
      (a, b) =>
        a.level - b.level ||
        delisted(a.item) - delisted(b.item) ||
        a.item.symbol.localeCompare(b.item.symbol, "en", { numeric: false }),
    )
    .slice(0, limit)
    .map(({ item }) => item);
}
