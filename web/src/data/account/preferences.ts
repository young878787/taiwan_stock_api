/**
 * 跟著帳號走的偏好。正本在伺服器；本機留一份供讀取與離線使用。
 * 改動先寫本機並標記未送，再合併送出；沒送成的留著標記，恢復連線或下次開啟時補送。整份覆寫，後送的為準。
 */
import type { ApiClient } from "../api";
import type { Preference, PreferenceRequest } from "../types/account";
import { ownKey, type LocalJson } from "./local_json";

export type PreferenceKey = Preference["key"];
export type PreferenceValue = PreferenceRequest["value"];

const KEYS: readonly PreferenceKey[] = [
  "drawing_defaults",
  "first_run",
  "indicator_favorites",
  "indicator_templates",
  "recent_symbols",
  "theme",
  "watchlist_view",
];

interface Saved {
  value: PreferenceValue;
  /** 還沒送到伺服器。 */
  unsent: boolean;
}

export interface Preferences {
  /** 開啟時讀一次伺服器；讀不到的沿用本機。不會丟例外。 */
  load(): Promise<void>;
  /** 沒存過時為 null。 */
  read(key: PreferenceKey): unknown;
  write(key: PreferenceKey, value: PreferenceValue): void;
  /** 立刻送出未送的（離開頁面、恢復連線、登出前）。 */
  flush(): Promise<void>;
}

export interface PreferencesOptions {
  api: Pick<ApiClient, "getPreference" | "putPreference">;
  store: LocalJson;
  userId: string;
  debounceMs?: number;
}

export const preferenceKey = (key: PreferenceKey, userId: string): string => ownKey(`kstock.preference.${key}`, userId);

/** 本機那一份的內容；伺服器有值時以伺服器為準，沒有時會把它送上去。 */
export const savedCopy = (value: PreferenceValue): Saved => ({ value, unsent: false });

export function createPreferences({ api, store, userId, debounceMs = 800 }: PreferencesOptions): Preferences {
  /** localStorage 不能用時只留在這個分頁。 */
  const memory = new Map<PreferenceKey, Saved>();
  const timers = new Map<PreferenceKey, ReturnType<typeof setTimeout>>();
  const sending = new Map<PreferenceKey, Promise<void>>();

  /** 每次都重讀：別的分頁可能剛改過。 */
  const saved = (key: PreferenceKey): Saved | null => {
    const own = store.read(preferenceKey(key, userId)) as Partial<Saved> | null;
    if (own === null || typeof own !== "object" || own.value === undefined || own.value === null) return memory.get(key) ?? null;
    return { value: own.value, unsent: own.unsent === true };
  };
  const save = (key: PreferenceKey, next: Saved) => {
    memory.set(key, next);
    store.write(preferenceKey(key, userId), next);
  };

  const drain = async (key: PreferenceKey): Promise<void> => {
    try {
      for (let now = saved(key); now?.unsent; now = saved(key)) {
        await api.putPreference(key, now.value);
        const after = saved(key);
        // 送出途中又改過：留著標記，再送一次
        if (after && JSON.stringify(after.value) === JSON.stringify(now.value)) save(key, savedCopy(now.value));
      }
    } catch {
      // 標記還在，之後補送
    }
  };
  /** 同一項同時只有一條送出流程。 */
  const send = (key: PreferenceKey): Promise<void> => {
    clearTimeout(timers.get(key));
    timers.delete(key);
    const running = sending.get(key) ?? drain(key).finally(() => sending.delete(key));
    sending.set(key, running);
    return running;
  };

  const loadOne = async (key: PreferenceKey): Promise<void> => {
    if (saved(key)?.unsent) return void send(key);
    let remote: Preference;
    try {
      remote = await api.getPreference(key);
    } catch {
      return;
    }
    const own = saved(key);
    if (own?.unsent) return; // 等回應時改過
    if (remote.value !== null) save(key, savedCopy(remote.value as PreferenceValue));
    else if (own) {
      save(key, { ...own, unsent: true });
      void send(key);
    }
  };

  return {
    load: async () => void (await Promise.all(KEYS.map(loadOne))),
    read: (key) => saved(key)?.value ?? null,
    write(key, value) {
      save(key, { value, unsent: true });
      clearTimeout(timers.get(key));
      timers.set(key, setTimeout(() => void send(key), debounceMs));
    },
    flush: async () => void (await Promise.all(KEYS.filter((key) => saved(key)?.unsent).map(send))),
  };
}
