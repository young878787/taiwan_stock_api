/**
 * 盤中行情：SSE 推送變動；看盤頁可見時定時回報正在看哪一檔、用哪一份自選清單，伺服器只查有人回報的標的。
 * 伺服器沒開盤中行情（off）時不再回報。
 *
 * 讀過的代碼之後靠推送保持最新，所以只補讀還沒讀過的；推送斷過（事件不補送）才全部重讀一次。
 */
import { effect, signal, untracked, type ReadonlySignal } from "@preact/signals";

import type { ApiClient, LiveQuote, LiveQuotesResponse } from "../../data";

/** 契約：每 30 秒回報一次，90 秒沒有回報視為離開。 */
const FOCUS_MS = 30_000;
const TIMEOUT_MS = 10_000;
/** 開頁時先等推送連上再讀，免得連上後又重讀一次；別的分頁持有連線時不會收到通知，不久等。 */
const CONNECT_WAIT_MS = 300;
/** 契約 live_quotes 一次最多回這麼多檔。 */
const BATCH = 100;

export type LiveStatus = LiveQuotesResponse["status"] & {
  /** 本機收到的時刻（毫秒），用來把落後秒數繼續往上數。 */
  receivedAt: number;
};

export interface LiveFeedDeps {
  api: Pick<ApiClient, "getLiveQuotes" | "postLiveFocus">;
  clientId: string;
  /** 正在看的標的；還沒有時為空字串。 */
  symbol: ReadonlySignal<string>;
  /** 使用中的自選清單。 */
  watchlist: ReadonlySignal<string | null>;
  /** 目前是不是看盤頁；其他頁面不用盤中行情，不回報也不讀。 */
  active: ReadonlySignal<boolean>;
  now?: () => number;
}

export function createLiveFeed({ api, clientId, symbol, watchlist, active, now = Date.now }: LiveFeedDeps) {
  const status = signal<LiveStatus | null>(null);
  const quotes = signal<ReadonlyMap<string, LiveQuote>>(new Map());
  /** 代碼 → 行情已確認到的時刻；伺服器還不支援時為 null。 */
  const covered = signal<ReadonlyMap<string, string> | null>(null);
  let wanted: readonly string[] = [];
  /** 這次推送連線期間讀過的代碼。 */
  const synced = new Set<string>();
  /** 推送第幾次連上：連上之前送出的請求可能漏掉斷線期間的變動，不算讀過。 */
  let connection = 0;
  let ready = false;
  let queued = false;
  let sending = false;
  let changed = false;
  let reading = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let waiting: ReturnType<typeof setTimeout> | undefined;

  const enabled = (): boolean =>
    ready && active.peek() && symbol.peek() !== "" && document.visibilityState === "visible" && status.peek()?.state !== "off";

  const receive = (document: LiveQuotesResponse): void => {
    status.value = { ...document.status, receivedAt: now() };
    // 推送與查詢可能交錯抵達：較舊的不蓋掉較新的
    const fresh = document.quotes.filter((q) => q.time >= (quotes.peek().get(q.symbol)?.time ?? ""));
    if (fresh.length > 0) quotes.value = new Map([...quotes.peek(), ...fresh.map((q) => [q.symbol, q] as const)]);
    if (!document.covered) return;
    const known = covered.peek();
    const later = Object.entries(document.covered).filter(([code, at]) => at > (known?.get(code) ?? ""));
    if (later.length > 0 || known === null) covered.value = new Map([...(known ?? []), ...later]);
  };

  // 連不上時由狀態輪詢提示，落後秒數會自己往上數；沒讀到的留到下次回報時再補
  const attempt = async (codes: readonly string[], request: (signal: AbortSignal) => Promise<LiveQuotesResponse>): Promise<boolean> => {
    const during = connection;
    try {
      receive(await request(AbortSignal.timeout(TIMEOUT_MS)));
    } catch {
      return false;
    }
    if (during === connection) for (const code of codes) synced.add(code);
    return true;
  };

  /** 依序送出：同時送兩筆時伺服器可能先收到新的、再被舊的蓋掉。 */
  const send = async (): Promise<void> => {
    if (sending) {
      changed = true;
      return;
    }
    clearTimeout(timer);
    if (!enabled()) return;
    sending = true;
    const code = symbol.peek();
    const list = watchlist.peek();
    const ok = await attempt([code], (signal) => api.postLiveFocus({ client_id: clientId, symbol: code, ...(list !== null && { watchlist_id: list }) }, signal));
    sending = false;
    if (changed) {
      changed = false;
      report();
    } else if (enabled()) timer = setTimeout(report, FOCUS_MS);
    if (ok) void read();
  };
  /** 同一輪的切股、切清單與定時回報只送最後的結果。 */
  function report(): void {
    if (queued) return;
    queued = true;
    queueMicrotask(() => {
      queued = false;
      void send();
    });
  }

  /** 還沒讀過的代碼。正在看的那檔由回報帶回來，不另外查。 */
  const missing = (): string[] => {
    const own = queued || sending ? symbol.peek() : null;
    return [...new Set([symbol.peek(), ...wanted])].filter((code) => code !== "" && code !== own && !synced.has(code));
  };
  const read = async (): Promise<void> => {
    if (reading) return;
    reading = true;
    let ok = true;
    for (let codes = missing(); ok && enabled() && codes.length > 0; codes = missing()) {
      const batch = codes.slice(0, BATCH);
      ok = await attempt(batch, (signal) => api.getLiveQuotes(batch, signal));
    }
    reading = false;
  };

  const resume = (): void => {
    clearTimeout(waiting);
    ready = true;
    report();
    void read();
  };

  return {
    status,
    quotes,
    covered,
    receive,
    /** 推送（重新）連上：斷線期間的變動不補送；伺服器也可能剛重啟，不記得這一頁在看什麼。 */
    connected(): void {
      connection += 1;
      synced.clear();
      resume();
    },
    /** 自選清單的標的；只查還沒讀過的。 */
    want(symbols: readonly string[]): void {
      wanted = symbols;
      void read();
    },
    /** 回傳停止函式。 */
    start(): () => void {
      waiting = setTimeout(resume, CONNECT_WAIT_MS);
      const stop = effect(() => {
        void [symbol.value, watchlist.value, active.value];
        untracked(report);
      });
      const onVisibility = () => {
        if (document.visibilityState === "visible") report();
        else clearTimeout(timer);
      };
      document.addEventListener("visibilitychange", onVisibility);
      return () => {
        ready = false;
        stop();
        clearTimeout(waiting);
        clearTimeout(timer);
        document.removeEventListener("visibilitychange", onVisibility);
      };
    },
  };
}

export type LiveFeed = ReturnType<typeof createLiveFeed>;
