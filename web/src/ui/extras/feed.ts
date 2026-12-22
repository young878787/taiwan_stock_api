/** 籌碼與比較標的的資料：依版面設定抓取，交給圖表（第二期 W3）。 */
import type { ReadonlySignal } from "@preact/signals";

import type { ChartPort } from "../../chart";
import type { ApiClient, BarsLoader, Layout } from "../../data";

export interface ExtrasDeps {
  api: ApiClient;
  /** 每檔比較標的各用一個載入器：同一個載入器只保留最後一次載入。 */
  createLoader: () => BarsLoader;
  layout: () => Layout | null;
  port: ReadonlySignal<ChartPort | null>;
  /** 目前顯示的標的；還沒載入時為 null。 */
  symbol: ReadonlySignal<string | null>;
  notify: (message: string) => void;
}

/** 重播截斷由圖表模組負責（ChartHost.replayDate），這裡交出去的是完整資料。 */
export const createExtrasFeed: (deps: ExtrasDeps) => object = () => ({});
