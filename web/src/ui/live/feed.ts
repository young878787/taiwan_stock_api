/**
 * 盤中行情：SSE 推送變動，頁面可見時定時回報正在看哪一檔（伺服器據此決定優先查誰、查多快）。
 * 伺服器沒開盤中行情（off）時不再回報。
 */
import { effect, signal, untracked, type ReadonlySignal } from "@preact/signals";

import type { ApiClient, LiveQuote, LiveQuotesResponse } from "../../data";

/** 契約：每 30 秒回報一次，90 秒沒有回報視為離開。 */
const FOCUS_MS = 30_000;
const SYMBOLS_MAX = 500;

export type LiveStatus = LiveQuotesResponse["status"] & {
  /** 本機收到的時刻（毫秒），用來把落後秒數繼續往上數。 */
  receivedAt: number;
};

export interface LiveFeedDeps {
  api: Pick<ApiClient, "getLiveQuotes" | "postLiveFocus">;
  clientId: string;
  /** 正在看的標的；還沒有時為空字串。 */
  symbol: ReadonlySignal<string>;
  now?: () => number;
}

export function createLiveFeed({ api, clientId, symbol, now = Date.now }: LiveFeedDeps) {
  const status = signal<LiveStatus | null>(null);
  const quotes = signal<ReadonlyMap<string, LiveQuote>>(new Map());
  let wanted: readonly string[] = [];

  const receive = (document: LiveQuotesResponse): void => {
    status.value = { ...document.status, receivedAt: now() };
    // 推送與查詢可能交錯抵達：較舊的不蓋掉較新的
    const fresh = document.quotes.filter((q) => q.time >= (quotes.peek().get(q.symbol)?.time ?? ""));
    if (fresh.length > 0) quotes.value = new Map([...quotes.peek(), ...fresh.map((q) => [q.symbol, q] as const)]);
  };
  // 連不上時由狀態輪詢提示；落後秒數會自己往上數
  const ignore = () => {};

  const focus = (): void => {
    const code = symbol.peek();
    if (code === "" || document.visibilityState !== "visible" || status.peek()?.state === "off") return;
    api.postLiveFocus({ client_id: clientId, symbol: code }).then(receive, ignore);
  };
  const refresh = (): void => {
    const codes = [...new Set([symbol.peek(), ...wanted])].filter((code) => code !== "").slice(0, SYMBOLS_MAX);
    if (codes.length > 0) api.getLiveQuotes(codes).then(receive, ignore);
  };

  return {
    status,
    quotes,
    receive,
    /** 推送（重新）連上：斷線期間的變動不補送，要自己取一次。 */
    refresh,
    /** 自選清單的標的；有新的才查。 */
    want(symbols: readonly string[]): void {
      const added = symbols.some((code) => !wanted.includes(code));
      wanted = symbols;
      if (added && status.peek()?.state !== "off") refresh();
    },
    /** 回傳停止函式。 */
    start(): () => void {
      const stop = effect(() => {
        if (symbol.value !== "") untracked(focus);
      });
      const timer = setInterval(focus, FOCUS_MS);
      document.addEventListener("visibilitychange", focus);
      return () => {
        stop();
        clearInterval(timer);
        document.removeEventListener("visibilitychange", focus);
      };
    },
  };
}

export type LiveFeed = ReturnType<typeof createLiveFeed>;
