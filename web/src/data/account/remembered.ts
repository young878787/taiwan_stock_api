/**
 * 這個瀏覽器目前是誰登入。用途：連不上伺服器時以他的本機資料開啟，以及登出或換人時通知其他分頁
 * （localStorage 的 storage 事件只會送到其他分頁）。登入憑證在 HttpOnly Cookie，這裡沒有任何金鑰。
 */
import type { AuthUser } from "../types/account";
import type { LocalJson } from "./local_json";

const KEY = "kstock.account";

function parse(value: unknown): AuthUser | null {
  const user = (value ?? {}) as Partial<Record<keyof AuthUser, unknown>>;
  if (typeof user.user_id !== "string" || typeof user.username !== "string") return null;
  if (user.role !== "admin" && user.role !== "member") return null;
  return { user_id: user.user_id, username: user.username, role: user.role };
}

export const rememberedUser = (store: LocalJson): AuthUser | null => parse(store.read(KEY));
export const rememberUser = (store: LocalJson, user: AuthUser | null): void => store.write(KEY, user);

/** 別的分頁登出（null）或換人登入時呼叫；回傳取消函式。 */
export function onUserChange(listener: (userId: string | null) => void): () => void {
  const onStorage = (event: StorageEvent) => {
    // key 為 null＝整個 localStorage 被清掉
    if (event.key !== KEY && event.key !== null) return;
    let next: unknown = null;
    try {
      next = JSON.parse(event.newValue ?? "null");
    } catch {
      // 壞掉的內容當作登出
    }
    listener(parse(next)?.user_id ?? null);
  };
  window.addEventListener("storage", onStorage);
  return () => window.removeEventListener("storage", onStorage);
}
