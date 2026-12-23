/** 收藏的指標（存在這台裝置）。 */
import { readLocal, writeLocal } from "../common/local_json";
import { ENTRIES } from "./search";

const KEY = "kstock.indicator-favorites";

export function readFavorites(): string[] {
  const saved = readLocal(KEY);
  // 依目錄順序；目錄拿掉的項目不留
  return Array.isArray(saved) ? ENTRIES.map(({ id }) => id).filter((id) => saved.includes(id)) : [];
}

/** 先重讀再寫：別的分頁可能剛改過。回傳新的清單。 */
export function toggleFavorite(id: string): string[] {
  const now = readFavorites();
  writeLocal(KEY, now.includes(id) ? now.filter((other) => other !== id) : [...now, id]);
  return readFavorites();
}
