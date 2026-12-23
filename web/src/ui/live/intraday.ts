/** 圖表目前標的的 15 分K：切到分K 時才抓，盤中由推送更新最後一根。 */
import { signal } from "@preact/signals";

import type { ApiClient, IntradayBarsResponse, IntradayColumns, LiveQuote } from "../../data";
import { mergeLiveBar } from "./today";

/** empty＝這一檔還沒有收錄到分K。 */
export type IntradayState = "idle" | "loading" | "ready" | "empty" | "error";

export function createIntradaySource({ api, onChange }: { api: Pick<ApiClient, "getIntradayBars">; onChange: (columns: IntradayColumns | null) => void }) {
  const state = signal<IntradayState>("idle");
  let symbol: string | null = null;
  let data: IntradayBarsResponse | null = null;
  let running: AbortController | null = null;

  const show = (next: IntradayBarsResponse) => {
    data = next;
    state.value = next.columns.time.length > 0 ? "ready" : "empty";
    onChange(next.columns);
  };
  const load = async (code: string): Promise<void> => {
    running?.abort();
    const controller = new AbortController();
    running = controller;
    if (data === null) state.value = "loading";
    try {
      const next = await api.getIntradayBars(code, controller.signal);
      if (!controller.signal.aborted) show(next);
    } catch {
      // 已經有資料時繼續顯示，下一根或換版時會再抓
      if (!controller.signal.aborted && data === null) state.value = "error";
    }
  };

  return {
    state,
    /** 要顯示哪一檔；null＝不在分K。 */
    open(next: string | null): void {
      if (next === symbol) return;
      running?.abort();
      const had = data !== null;
      symbol = next;
      data = null;
      state.value = "idle";
      if (had) onChange(null);
      if (next !== null) void load(next);
    },
    refresh(): void {
      if (symbol !== null) void load(symbol);
    },
    receive(quote: LiveQuote | undefined): void {
      if (!data || !quote || quote.symbol !== symbol) return;
      const before = data.columns.time.length;
      const next = mergeLiveBar(data, quote);
      if (next === data) return;
      show(next);
      // 推送只帶目前這根：換根時重抓，補上前一根最後的變動
      if (next.columns.time.length > before) void load(symbol);
    },
  };
}
