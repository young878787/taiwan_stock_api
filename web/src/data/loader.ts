/** 載入流程（D4）：meta → tail（立即可畫）→ hist（背景補）。 */
import type { ApiClient, Revalidated } from "./api";
import { tolerantCache, type DataCache } from "./cache";
import { concatColumns, emptyColumns, type BarColumns } from "./columns";
import { ApiError } from "./http";
import { decodeKbr } from "./kbr1";
import { createShare, type Share } from "./reading/share";
import type { SymbolListResponse, SymbolMeta } from "./types/market";

export type LoadEvent =
  | { type: "meta"; symbol: string; meta: SymbolMeta; offline: boolean }
  /** 只含最近一段，可先畫。沒有 tail 分塊時 n=0。 */
  | { type: "tail"; symbol: string; meta: SymbolMeta; bars: BarColumns }
  /** 全部歷史（hist + tail）。 */
  | { type: "complete"; symbol: string; meta: SymbolMeta; bars: BarColumns };

export type LoadOutcome = "complete" | "aborted";

export interface BarsLoader {
  /**
   * 載入一檔並以 onEvent 分段回報。呼叫時取消前一次載入；被取消的載入不再回報任何事件並回傳 "aborted"。
   * 同時顯示多檔時，每個畫面位置用一個 loader。
   */
  load(symbol: string, onEvent: (event: LoadEvent) => void): Promise<LoadOutcome>;
  cancel(): void;
}

export interface LoaderDeps {
  api: Pick<ApiClient, "getSymbolMeta" | "getChunk">;
  cache: DataCache;
  onCacheError?: (error: unknown) => void;
  /** 同一頁的載入器給同一個，同時要同一檔時只送一次請求。 */
  share?: Share;
}

interface Snapshot<T> {
  etag: string | null;
  data: T;
}

type Chunk = SymbolMeta["chunks"][number];

/**
 * 以快取的 ETag 重驗證；連不上或伺服器錯誤（0／5xx）時退回快取並標示 offline。
 * 不寫快取：由呼叫端在相關資料都到齊後才提交。
 */
async function revalidate<T>(
  cache: DataCache,
  key: string,
  request: (etag: string | null) => Promise<Revalidated<T>>,
): Promise<Snapshot<T> & { offline: boolean }> {
  const cached = (await cache.get(key)) as Snapshot<T> | undefined;
  try {
    const result = await request(cached?.etag ?? null);
    if (!result.notModified) return { data: result.data, etag: result.etag, offline: false };
    // 只有帶了 etag（即有快取）才可能收到 304
    return { ...(cached as Snapshot<T>), offline: false };
  } catch (error) {
    if (cached && error instanceof ApiError && (error.status === 0 || error.status >= 500)) return { ...cached, offline: true };
    throw error;
  }
}

export function createBarsLoader({ api, cache: rawCache, onCacheError = () => {}, share = createShare() }: LoaderDeps): BarsLoader {
  const cache = tolerantCache(rawCache, onCacheError);
  let current: AbortController | null = null;

  const decodeChunk = (buffer: ArrayBuffer, chunk: Chunk): BarColumns => {
    const bars = decodeKbr(buffer);
    if (buffer.byteLength !== chunk.bytes || bars.n !== chunk.rows) {
      throw new Error(`分塊與 meta 不符：${chunk.url}（${buffer.byteLength} bytes／${bars.n} 列）`);
    }
    return bars;
  };

  const loadChunk = async (chunk: Chunk | undefined, signal: AbortSignal): Promise<BarColumns> => {
    if (!chunk) return emptyColumns();
    const key = `chunk:${chunk.url}`;
    // 連同讀寫快取一起共用：剛下載完還沒寫進快取時，別人不會再抓一次
    return share.read(key, (shared) => fetchChunk(chunk, key, shared), signal);
  };
  const fetchChunk = async (chunk: Chunk, key: string, signal: AbortSignal): Promise<BarColumns> => {
    const hit = await cache.get(key);
    if (hit instanceof ArrayBuffer) {
      try {
        return decodeChunk(hit, chunk);
      } catch (error) {
        onCacheError(error);
        await cache.delete([key]);
      }
    }
    const buffer = await api.getChunk(chunk.url, signal);
    const bars = decodeChunk(buffer, chunk);
    await cache.set(key, buffer);
    return bars;
  };

  /** 分塊都到齊後才換掉快照，並刪除同一標的的舊分塊。 */
  const commit = async (symbol: string, meta: SymbolMeta, etag: string | null): Promise<void> => {
    await cache.set(`meta:${symbol}`, { etag, data: meta });
    const keep = new Set(meta.chunks.map((chunk) => `chunk:${chunk.url}`));
    const prefix = `chunk:/serve/bars/daily/${symbol}.`;
    const stale = (await cache.keys()).filter((key) => key.startsWith(prefix) && !keep.has(key));
    if (stale.length > 0) await cache.delete(stale);
  };

  const run = async (symbol: string, signal: AbortSignal, emit: (event: LoadEvent) => void): Promise<void> => {
    const {
      data: meta,
      etag,
      offline,
    } = await share.read(
      `meta:${symbol}`,
      (shared) => revalidate<SymbolMeta>(cache, `meta:${symbol}`, (cachedEtag) => api.getSymbolMeta(symbol, { etag: cachedEtag, signal: shared })),
      signal,
    );
    signal.throwIfAborted();
    if (meta.symbol !== symbol) throw new Error(`meta 的代碼 ${meta.symbol} 與要求的 ${symbol} 不符`);
    emit({ type: "meta", symbol, meta, offline });
    signal.throwIfAborted();

    const tail = await loadChunk(meta.chunks.find((c) => c.part === "tail"), signal);
    signal.throwIfAborted();
    emit({ type: "tail", symbol, meta, bars: tail });
    signal.throwIfAborted();

    const hist = await loadChunk(meta.chunks.find((c) => c.part === "hist"), signal);
    signal.throwIfAborted();
    const bars = concatColumns(hist, tail);
    if (!offline) await commit(symbol, meta, etag);
    signal.throwIfAborted();
    emit({ type: "complete", symbol, meta, bars });
  };

  return {
    async load(symbol, onEvent) {
      current?.abort();
      const controller = new AbortController();
      current = controller;
      const { signal } = controller;
      try {
        await run(symbol, signal, onEvent);
        return "complete";
      } catch (error) {
        if (signal.aborted) return "aborted";
        throw error;
      }
    },
    cancel() {
      current?.abort();
    },
  };
}

/** 標的清單（搜尋用）：以 ETag 重驗證，離線時用快取。 */
export async function loadSymbolList(
  { api, cache: rawCache, onCacheError = () => {} }: { api: Pick<ApiClient, "getSymbols">; cache: DataCache; onCacheError?: (error: unknown) => void },
  signal?: AbortSignal,
): Promise<{ list: SymbolListResponse; offline: boolean }> {
  const cache = tolerantCache(rawCache, onCacheError);
  const { data, etag, offline } = await revalidate<SymbolListResponse>(cache, "symbols", (cachedEtag) =>
    api.getSymbols({ etag: cachedEtag, ...(signal && { signal }) }),
  );
  if (!offline) await cache.set("symbols", { etag, data });
  return { list: data, offline };
}
