/** 新增指標對話框的項目（技術指標＋籌碼）、分類與搜尋。 */
import type { ChipsKind } from "../../chart";
import { catalog } from "../../indicators/catalog";
import type { IndicatorSpec } from "../../indicators/types";
import { CHIPS_NAMES } from "../format/labels";

export type Category = NonNullable<IndicatorSpec["category"]> | "chips";

export interface Entry {
  kind: "indicator" | "chips";
  /** 指標代號或籌碼種類；兩者不重複，收藏以此記錄。 */
  id: string;
  name: string;
  summary: string;
  category: Category;
  /** 比對用的英文代號與別名。 */
  aliases: string[];
}

export const CATEGORIES: readonly (readonly [Category, string])[] = [
  ["trend", "趨勢"],
  ["momentum", "動能"],
  ["volatility", "波動"],
  ["volume", "量能"],
  ["chips", "籌碼"],
];

const chips = (id: ChipsKind, summary: string, aliases: string[]): Entry => ({ kind: "chips", id, name: CHIPS_NAMES[id], summary, category: "chips", aliases });

export const ENTRIES: readonly Entry[] = [
  ...catalog.indicators.map(({ id, name, short_name = "", category = "trend", summary = "", keywords = [] }) => ({
    kind: "indicator" as const,
    id,
    name,
    summary,
    category,
    aliases: [id, short_name, ...keywords],
  })),
  chips("institutional", "外資、投信、自營商每日買賣超", ["法人", "外資", "投信", "自營商", "買賣超", "institutional"]),
  chips("margin", "融資、融券餘額與券資比", ["融資", "融券", "券資比", "信用交易", "margin"]),
];

/** 全形轉半形、去空白、不分大小寫。 */
const normalize = (text: string): string => text.normalize("NFKC").replace(/\s+/g, "").toLowerCase();

/** 完全相同 0、開頭相同 1、包含 2、不符 null。 */
export function matchRank(texts: readonly string[], query: string): number | null {
  const wanted = normalize(query);
  const ranks = texts.map(normalize).flatMap((text) => (text === wanted ? [0] : text.startsWith(wanted) ? [1] : text.includes(wanted) ? [2] : []));
  return ranks.length > 0 ? Math.min(...ranks) : null;
}

/** 比對中文名、英文代號與關鍵字；越吻合越前面，同級維持目錄順序。 */
export function searchEntries(query: string): Entry[] {
  return ENTRIES.flatMap((entry) => {
    const rank = matchRank([entry.name, ...entry.aliases], query);
    return rank === null ? [] : [{ entry, rank }];
  })
    .sort((a, b) => a.rank - b.rank)
    .map(({ entry }) => entry);
}
