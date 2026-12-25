// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types

/**
 * POST /api/v2/auth/login、GET /api/v2/auth/me
 * 目前登入的使用者。登入成功時另以 Set-Cookie 給登入憑證（HttpOnly，前端讀不到也不必保管）。
 */
export interface AuthUser {
  /**
   * 本機快取與待送佇列依它分人
   */
  user_id: string;
  username: string;
  /**
   * admin 另可看日誌、工作紀錄、告警明細與 /metrics
   */
  role: "admin" | "member";
}
/**
 * POST /api/v2/auth/login
 * 帳號不存在、停用與密碼錯誤的回應相同（401）；同一帳號 15 分鐘內錯 5 次回 429 與 Retry-After。
 */
export interface LoginRequest {
  username: string;
  password: string;
}
/**
 * POST /api/v2/auth/password
 * 改自己的密碼；成功後其他裝置全部登出，這個瀏覽器換發新的登入憑證。
 */
export interface PasswordRequest {
  current_password: string;
  new_password: string;
}
/**
 * /api/v2/user/preferences/{key}
 * 一項使用者偏好；內容由前端解讀，伺服器只保存。沒存過時 value 與 updated_at 都是 null。
 */
export interface Preference {
  key: "drawing_defaults" | "first_run" | "indicator_favorites" | "indicator_templates" | "recent_symbols" | "theme" | "watchlist_view";
  /**
   * 任意 JSON
   */
  value: unknown;
  updated_at: string | null;
}
/**
 * PUT /api/v2/user/preferences/{key}
 * 整份覆寫，後寫的為準。null 代表沒存過，所以不能寫入 null。
 */
export interface PreferenceRequest {
  value:
    | {
        [k: string]: unknown;
      }
    | unknown[]
    | string
    | number
    | boolean;
}
