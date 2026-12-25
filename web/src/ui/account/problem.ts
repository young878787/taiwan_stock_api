/** 登入與改密碼失敗時給使用者看的說明。 */
import { ApiError } from "../../data";

export function accountProblem(error: unknown): string {
  if (!(error instanceof ApiError) || error.status === 0) return "無法連線到伺服器";
  if (error.status === 422) return "帳號或密碼的格式不對；新密碼要 8～128 個字";
  return typeof error.detail === "string" && error.status !== 500 ? error.detail : `伺服器錯誤（HTTP ${error.status}）`;
}
