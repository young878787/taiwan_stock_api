/** API 的傳輸層：base URL、登入狀態、條件請求與統一錯誤。登入憑證是瀏覽器自動帶的 Cookie。 */

export class ApiError extends Error {
  override readonly name = "ApiError";

  constructor(
    /** HTTP 狀態碼；0＝連不上（沒有回應）。 */
    readonly status: number,
    /** 伺服器的 detail；422 時為陣列。 */
    readonly detail: string | unknown[],
    /** 回應的 X-Request-ID，查伺服器日誌用。 */
    readonly requestId: string | null,
  ) {
    super(`API ${status}: ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
  }
}

export interface HttpOptions {
  /** 例如 "http://127.0.0.1:8000"；省略＝同源。 */
  baseUrl?: string;
  /**
   * 這個用戶端代表誰。伺服器發現與登入憑證不是同一人時回 401：別的分頁換人登入後，
   * 這一頁還沒送完的東西才不會存進別人的帳號。
   */
  userId?: string;
  /** 收到 401：登入已失效或換人。 */
  onSignedOut?: () => void;
  fetch?: typeof fetch;
}

export type Query = Record<string, string | number | boolean | undefined>;

export interface HttpRequest {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  query?: Query;
  body?: unknown;
  /** 帶 If-None-Match；此時 304 不視為錯誤。 */
  etag?: string | null;
  signal?: AbortSignal | undefined;
  /** 頁面關閉時不要取消；PUT、DELETE 一律如此，POST 只有可重送的請求才開。 */
  keepalive?: boolean;
}

export type Send = <T>(path: string, request: HttpRequest, read: (response: Response) => Promise<T>) => Promise<T>;

/**
 * 寫入與刪除帶 keepalive，重整或關閉分頁時不會被瀏覽器取消。
 * 瀏覽器對進行中的 keepalive 本體有 64 KiB 的總量上限，超過會直接拒絕，故留一半餘裕。
 */
const KEEPALIVE_LIMIT_BYTES = 32_000;

const isAbort = (error: unknown): boolean => error instanceof Error && error.name === "AbortError";
const messageOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));

async function errorFrom(response: Response): Promise<ApiError> {
  const text = await response.text().catch(() => "");
  let detail: string | unknown[] = text || response.statusText;
  let requestId = response.headers.get("X-Request-ID");
  try {
    const body = JSON.parse(text) as { detail?: string | unknown[]; request_id?: string };
    detail = body.detail ?? detail;
    requestId ??= body.request_id ?? null;
  } catch {
    // 反向代理的錯誤頁不是 JSON：detail 保留原文
  }
  return new ApiError(response.status, detail, requestId);
}

export function createHttp(options: HttpOptions): Send {
  const base = (options.baseUrl ?? "").replace(/\/+$/, "");
  // 直接存 fetch 參照再呼叫會在瀏覽器拋 Illegal invocation，故包一層
  const doFetch: typeof fetch = options.fetch ?? ((input, init) => fetch(input, init));

  return async (path, request, read) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(request.query ?? {})) {
      if (value !== undefined) query.set(key, String(value));
    }
    const url = `${base}${path}${query.size > 0 ? `?${query}` : ""}`;

    const headers = new Headers();
    if (options.userId) headers.set("X-Kstock-User", options.userId);
    if (request.etag) headers.set("If-None-Match", request.etag);
    const init: RequestInit = { method: request.method ?? "GET", headers };
    if (request.body !== undefined) {
      headers.set("Content-Type", "application/json");
      init.body = JSON.stringify(request.body);
    }
    if (request.signal) init.signal = request.signal;
    if (request.keepalive ?? (init.method === "PUT" || init.method === "DELETE")) {
      const size = typeof init.body === "string" ? new TextEncoder().encode(init.body).length : 0;
      if (size <= KEEPALIVE_LIMIT_BYTES) init.keepalive = true;
    }

    let response: Response;
    try {
      response = await doFetch(url, init);
    } catch (error) {
      if (request.signal?.aborted || isAbort(error)) throw error;
      throw new ApiError(0, messageOf(error), null);
    }
    if (response.status === 401) options.onSignedOut?.();
    if (!response.ok && !(response.status === 304 && request.etag)) throw await errorFrom(response);
    try {
      return await read(response);
    } catch (error) {
      if (request.signal?.aborted || isAbort(error)) throw error;
      // 本體讀到一半斷線（TypeError）視為連不上；其餘是內容不合法
      const status = error instanceof TypeError ? 0 : response.status;
      throw new ApiError(status, messageOf(error), response.headers.get("X-Request-ID"));
    }
  };
}

/** 給使用者看的一句話；伺服器內部錯誤附請求編號，方便查日誌。 */
export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) return error instanceof Error ? error.message : String(error);
  const detail = typeof error.detail === "string" ? error.detail : "請求內容不合格式";
  if (error.status === 0) return "連不上伺服器";
  if (error.status === 401) return "登入已失效，請重新登入";
  if (error.status < 500 || error.status === 503) return detail;
  return `伺服器回應 ${error.status}：${detail}${error.requestId ? `（請求編號 ${error.requestId}）` : ""}`;
}
