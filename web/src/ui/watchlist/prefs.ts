/** 觀察清單的顯示設定（這台裝置自己的，不進清單文件）。 */
import { signal } from "@preact/signals";

import { readLocal, writeLocal } from "../common/local_json";
import type { Sort, SortKey } from "./arrange";

export interface Prefs {
  volume: boolean;
  sort: Sort | null;
  detailOpen: boolean;
  /** 詳情卡高度（px）。 */
  detailHeight: number;
}

const KEY = "kstock.watchlist";
const SORT_KEYS: readonly SortKey[] = ["symbol", "close", "change", "change_pct", "volume_shares"];
export const MIN_DETAIL = 120;
const DEFAULT_DETAIL = 400;

export function parsePrefs(value: unknown, detailOpen: boolean): Prefs {
  const saved = (value !== null && typeof value === "object" ? value : {}) as Partial<Record<keyof Prefs, unknown>>;
  const sort = saved.sort as Partial<Sort> | null | undefined;
  const height = saved.detailHeight;
  return {
    volume: saved.volume === true,
    sort: sort?.key && SORT_KEYS.includes(sort.key) ? { key: sort.key, descending: sort.descending === true } : null,
    detailOpen: typeof saved.detailOpen === "boolean" ? saved.detailOpen : detailOpen,
    detailHeight: typeof height === "number" && Number.isFinite(height) ? Math.max(MIN_DETAIL, height) : DEFAULT_DETAIL,
  };
}

/** detailOpen：這台裝置沒存過時，詳情卡預設開或收。 */
export function createPrefs(detailOpen: boolean) {
  const value = signal(parsePrefs(readLocal(KEY), detailOpen));
  return {
    value,
    set(patch: Partial<Prefs>): void {
      value.value = { ...value.value, ...patch };
      writeLocal(KEY, value.value);
    },
  };
}
