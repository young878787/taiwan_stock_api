/**
 * 清單的行情：一次查一整份清單。更新時機只有三個——清單多了沒查過的代碼（只補那幾檔）、
 * 切回分頁或伺服器恢復（版本沒變也可能更正暫定成交量）、資料版本變了；行情是收盤資料，不輪詢。
 */
import { signal } from "@preact/signals";

import type { ApiClient } from "../../data";
import type { QuoteItem } from "./arrange";

/** 頻繁切換分頁時不重複查。 */
const REFRESH_GAP_MS = 10_000;

export function createQuotes({ api, now = Date.now }: { api: Pick<ApiClient, "getQuotes">; now?: () => number }) {
  const items = signal<ReadonlyMap<string, QuoteItem>>(new Map());
  /** 最近一次查詢失敗：畫面上可能是舊資料。 */
  const failed = signal(false);
  let wanted: readonly string[] = [];
  /** 查過的代碼，含伺服器說沒有的。 */
  let known = new Set<string>();
  let version: string | null = null;
  let asked: string | null = null;
  let last = -Infinity;
  let running: AbortController | null = null;

  const fetch = async (symbols: readonly string[]): Promise<void> => {
    running?.abort();
    if (symbols.length === 0) return;
    const controller = new AbortController();
    running = controller;
    last = now();
    try {
      const response = await api.getQuotes(symbols, controller.signal);
      if (controller.signal.aborted) return;
      // 版本不同就整批換掉，不把兩天的行情混在一張表
      const same = response.data_version === version;
      const next = new Map(same ? items.peek() : []);
      for (const code of response.missing) next.delete(code);
      for (const quote of response.quotes) next.set(quote.symbol, quote);
      known = new Set([...(same ? known : []), ...symbols]);
      version = response.data_version;
      items.value = next;
      failed.value = false;
    } catch {
      if (controller.signal.aborted) return;
      failed.value = true;
    } finally {
      if (running === controller) running = null;
    }
    // 換版時只查了一部分，把其餘的補齊
    const rest = wanted.filter((code) => !known.has(code));
    if (!failed.peek() && rest.length > 0 && !controller.signal.aborted) await fetch(rest);
  };

  return {
    items,
    failed,
    /** 目前顯示的清單；只查沒查過的。 */
    want(symbols: readonly string[]): void {
      wanted = symbols;
      const fresh = symbols.filter((code) => !known.has(code));
      if (fresh.length > 0) void fetch(fresh);
    },
    /**
     * 一輪只判斷一次。current：狀態端點回報的資料版本，同一版本只重查一次；resumed：剛切回分頁或伺服器恢復。
     * 換版與上次失敗不受間隔限制。
     */
    settle(current: string | null, resumed: boolean): void {
      const newer = current !== null && current !== asked;
      // 還在路上的那次早於換版：重新讀，不等它
      const outdated = newer && version !== current && (version !== null || asked !== null);
      if (newer) asked = current;
      if (outdated || (resumed && (failed.peek() || now() - last >= REFRESH_GAP_MS))) void fetch(wanted);
    },
  };
}

export type QuoteStore = ReturnType<typeof createQuotes>;
