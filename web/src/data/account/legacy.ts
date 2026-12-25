/**
 * 加入帳號之前留在這個瀏覽器的設定（不分人）：由第一個登入的管理者接手一次，舊鍵隨即移除，
 * 之後登入的人不會拿到。偏好複製成他的本機副本；伺服器還沒有該項時，`Preferences.load` 會送上去。
 */
import { ownKey, type LocalJson } from "./local_json";
import { preferenceKey, savedCopy, type PreferenceKey, type PreferenceValue } from "./preferences";

const PREFERENCES: Record<string, PreferenceKey> = {
  "kstock.drawing": "drawing_defaults",
  "kstock.first-run": "first_run",
  "kstock.indicator-favorites": "indicator_favorites",
  "kstock.indicator-templates": "indicator_templates",
  "kstock.recents": "recent_symbols",
  "kstock.watchlist": "watchlist_view",
};
const SESSION = "kstock.session";
const PENDING_LAYOUT = "kstock.pending-layout";
/** 不分人的待送線條（IndexedDB）；由 `createOutbox` 接手。 */
export const LEGACY_OUTBOX = "kstock-outbox";

export function adoptLegacy(store: LocalJson, userId: string): void {
  const keep = (key: string, value: unknown) => {
    if (store.read(key) === null) store.write(key, value);
  };
  const preference = (key: PreferenceKey, value: unknown) => keep(preferenceKey(key, userId), savedCopy(value as PreferenceValue));

  for (const [old, key] of Object.entries(PREFERENCES)) {
    const value = store.read(old);
    if (value === null) continue;
    preference(key, value);
    store.write(old, null);
  }
  const session = store.read(SESSION);
  if (session !== null && typeof session === "object") {
    const { theme, ...pointers } = session as Record<string, unknown>;
    if (theme === "light" || theme === "dark") preference("theme", theme);
    keep(ownKey(SESSION, userId), pointers);
    store.write(SESSION, null);
  }
  const pending = store.read(PENDING_LAYOUT);
  if (pending !== null) {
    keep(ownKey(PENDING_LAYOUT, userId), pending);
    store.write(PENDING_LAYOUT, null);
  }
}
