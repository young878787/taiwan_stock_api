/**
 * 目前登入的人與跟著他走的偏好。登入後才設定，之後整頁生命週期不變：換人一律重新載入頁面，
 * 前一個人的狀態不會留在記憶體裡。
 */
import {
  createApiClient,
  createLocalJson,
  createPreferences,
  type ApiClient,
  type AuthUser,
  type PreferenceKey,
  type Preferences,
  type PreferenceValue,
} from "../../data";

export interface Account {
  user: AuthUser;
  api: ApiClient;
  preferences: Preferences;
}

let active: Account | null = null;

export function activate(account: Account): void {
  active = account;
}

export function openAccount(user: AuthUser): Account {
  const store = createLocalJson();
  // 登入失效（停用、別處改密碼）或別的分頁換了人：重新載入，由登入流程決定去向
  const api = createApiClient({ userId: user.user_id, onSignedOut: () => location.reload() });
  return { user, api, preferences: createPreferences({ api, store, userId: user.user_id }) };
}

export function currentAccount(): Account {
  if (!active) throw new Error("還沒有登入");
  return active;
}

export const readPreference = (key: PreferenceKey): unknown => active?.preferences.read(key) ?? null;
export const writePreference = (key: PreferenceKey, value: PreferenceValue): void => active?.preferences.write(key, value);
