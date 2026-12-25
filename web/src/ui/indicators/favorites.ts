/** 收藏的指標（跟著帳號）。 */
import { readPreference, writePreference } from "../account/current";
import { ENTRIES } from "./search";

export function readFavorites(): string[] {
  const saved = readPreference("indicator_favorites");
  // 依目錄順序；目錄拿掉的項目不留
  return Array.isArray(saved) ? ENTRIES.map(({ id }) => id).filter((id) => saved.includes(id)) : [];
}

/** 先重讀再寫：別的分頁可能剛改過。回傳新的清單。 */
export function toggleFavorite(id: string): string[] {
  const now = readFavorites();
  writePreference("indicator_favorites", now.includes(id) ? now.filter((other) => other !== id) : [...now, id]);
  return readFavorites();
}
