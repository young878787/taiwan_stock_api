/** 測試用的偏好：正式的 `createPreferences` 接上記憶體裡的 localStorage 與伺服器。 */
import { createPreferences, type ApiClient, type LocalJson, type Preference, type Preferences } from "../../../src/data";
import { activate } from "../../../src/ui/account/current";

export function memoryJson(initial: Record<string, unknown> = {}): LocalJson & { map: Map<string, unknown> } {
  const map = new Map(Object.entries(initial));
  return {
    map,
    read: (key) => structuredClone(map.get(key) ?? null),
    write: (key, value) => void (value === null ? map.delete(key) : map.set(key, structuredClone(value))),
  };
}

export function fakePreferences({ store = memoryJson() as LocalJson, userId = "u", server = new Map<string, unknown>(), debounceMs = 0 } = {}) {
  const state = { offline: false, puts: [] as [string, unknown][] };
  const api = {
    async getPreference(key: Preference["key"]) {
      if (state.offline) throw new Error("連不上");
      return { key, value: server.get(key) ?? null } as Preference;
    },
    async putPreference(key: Preference["key"], value: unknown) {
      if (state.offline) throw new Error("連不上");
      state.puts.push([key, value]);
      server.set(key, value);
    },
  };
  return { preferences: createPreferences({ api, store, userId, debounceMs }), server, state };
}

export const signInForTest = (preferences: Preferences): void =>
  activate({ user: { user_id: "u", username: "owner", role: "admin" }, api: {} as ApiClient, preferences });
