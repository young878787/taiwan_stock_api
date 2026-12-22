/** 第一次使用時的預設值與新文件。 */
import { uuid } from "../../chart/model/drawing/drawings";
import type { Layout, Watchlist } from "../../data";
import { defaultParams } from "../../indicators/catalog";

export const DEFAULT_SYMBOL = "2330";

export const newLayout = (name = "預設", from?: Layout): Layout => ({
  schema_version: 1,
  id: uuid(),
  name,
  interval: from?.interval ?? "1d",
  adjust: from?.adjust ?? "none",
  indicators: from?.indicators ?? ["sma", "vol_ma"].map((id) => ({ id, params: defaultParams(id) })),
  updated_at: new Date().toISOString(),
});

export const newWatchlist = (name = "自選", symbols: string[] = []): Watchlist => ({
  id: uuid(),
  name,
  symbols,
  updated_at: new Date().toISOString(),
});

export const MAX_SYMBOLS = 500;

export const addSymbol =
  (symbol: string) =>
  (list: Watchlist): Watchlist =>
    list.symbols.includes(symbol) || list.symbols.length >= MAX_SYMBOLS ? list : { ...list, symbols: [...list.symbols, symbol] };

export const removeSymbol =
  (symbol: string) =>
  (list: Watchlist): Watchlist =>
    list.symbols.includes(symbol) ? { ...list, symbols: list.symbols.filter((s) => s !== symbol) } : list;

/** 上移（-1）或下移（+1）一格。 */
export const moveSymbol =
  (symbol: string, delta: -1 | 1) =>
  (list: Watchlist): Watchlist => {
    const from = list.symbols.indexOf(symbol);
    const to = from + delta;
    if (from < 0 || to < 0 || to >= list.symbols.length) return list;
    const symbols = [...list.symbols];
    symbols[from] = symbols[to] as string;
    symbols[to] = symbol;
    return { ...list, symbols };
  };
