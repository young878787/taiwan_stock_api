/** IndexedDB 鍵值快取（分塊以內容雜湊 URL 為鍵，永不過期；meta 與清單以 ETag 重驗證）。 */
import { createStore, delMany, get, keys, set } from "idb-keyval";

export interface DataCache {
  get(key: string): Promise<unknown>;
  set(key: string, value: unknown): Promise<void>;
  delete(keys: string[]): Promise<void>;
  keys(): Promise<string[]>;
}

export function createIdbCache(databaseName = "kstock-data"): DataCache {
  const store = createStore(databaseName, "cache");
  return {
    get: (key) => get(key, store),
    set: (key, value) => set(key, value, store),
    delete: (list) => delMany(list, store),
    keys: () => keys<string>(store),
  };
}

/** 快取只是加速與離線備援：讀寫失敗（無痕模式、配額滿）一律回報後當作沒有快取。 */
export function tolerantCache(cache: DataCache, onError: (error: unknown) => void): DataCache {
  const guard = async <T>(operation: () => Promise<T>, fallback: T): Promise<T> => {
    try {
      return await operation();
    } catch (error) {
      onError(error);
      return fallback;
    }
  };
  return {
    get: (key) => guard(() => cache.get(key), undefined),
    set: (key, value) => guard(() => cache.set(key, value), undefined),
    delete: (list) => guard(() => cache.delete(list), undefined),
    keys: () => guard(() => cache.keys(), []),
  };
}
