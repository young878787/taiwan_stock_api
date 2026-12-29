/**
 * 盤中行情：SSE 推送變動；看盤頁可見時定時回報正在看哪一檔、用哪一份自選清單，伺服器只查有人回報的標的。
 * 伺服器沒開盤中行情（off）時不再回報。沒有動作滿 30 分鐘也停止回報，一有動作或回到前景就恢復（ADR 0021）。
 *
 * 讀過的代碼之後靠推送保持最新，所以只補讀還沒讀過的；推送斷過（事件不補送）才全部重讀一次。
 */
import { effect, signal, untracked, type ReadonlySignal } from "@preact/signals";

import type { ApiClient, LiveQuote, LiveQuotesResponse } from "../../data";

/** 契約：每 30 秒回報一次，90 秒沒有回報視為離開。 */
const FOCUS_MS = 30_000;
const TIMEOUT_MS = 10_000;
/** 多久沒有動作就不再回報；伺服器在最後一次回報的 90 秒後停查。 */
const IDLE_MS = 30 * 60_000;
/** 算「有動作」的事件。不聽 scroll：程式自己捲動也會觸發，而使用者捲動必有滾輪、觸控、按鍵或拖捲軸。 */
const ACTIONS = ["pointermove", "pointerdown", "wheel", "touchmove", "keydown"] as const;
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
  /** 太久沒有動作，已停止回報。 */
  const idle = signal(false);
  let actedAt = now();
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
  let resting: ReturnType<typeof setTimeout> | undefined;

  const enabled = (): boolean =>
    ready && !idle.peek() && active.peek() && symbol.peek() !== "" && document.visibilityState === "visible" && status.peek()?.state !== "off";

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

  /** 清單中還沒讀過的代碼。正在看的那檔一律由回報帶回來，不另外查。 */
  const missing = (): string[] => [...new Set(wanted)].filter((code) => code !== symbol.peek() && !synced.has(code));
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

  /** 期間有過動作就補等剩下的時間，所以每次動作只需要記時刻。 */
  const rest = (): void => {
    const left = actedAt + IDLE_MS - now();
    if (left > 0) {
      resting = setTimeout(rest, left);
      return;
    }
    idle.value = true;
    clearTimeout(timer);
  };
  const act = (): void => {
    actedAt = now();
    if (!idle.peek()) return;
    idle.value = false;
    rest();
    report();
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
    idle,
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
      actedAt = now();
      rest();
      const stop = effect(() => {
        void [symbol.value, watchlist.value, active.value];
        untracked(report);
      });
      const onVisibility = () => {
        if (document.visibilityState === "visible") {
          act();
          report();
        } else clearTimeout(timer);
      };
      document.addEventListener("visibilitychange", onVisibility);
      // capture：圖表與對話框會攔下事件，不往上傳
      for (const action of ACTIONS) document.addEventListener(action, act, { capture: true, passive: true });
      return () => {
        ready = false;
        stop();
        clearTimeout(waiting);
        clearTimeout(timer);
        clearTimeout(resting);
        document.removeEventListener("visibilitychange", onVisibility);
        for (const action of ACTIONS) document.removeEventListener(action, act, { capture: true });
      };
    },
  };
}

export type LiveFeed = ReturnType<typeof createLiveFeed>;
