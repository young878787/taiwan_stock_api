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
