/** 共用進行中的讀取：同一頁有兩個畫面同時要同一份資源時，只送一次請求。 */

export interface Share {
  /**
   * 相同的 key 正在讀就一起等，否則呼叫 start。完成或失敗即釋放，不留結果。
   * 取消只影響自己這一個等待者；最後一個也取消時才真的中止請求。
   */
  read<T>(key: string, start: (signal: AbortSignal) => Promise<T>, signal?: AbortSignal): Promise<T>;
  /** 資料換版或斷線恢復：之後的讀取不再加入先前送出的請求，它可能早於新資料。 */
  renew(): void;
}

interface Running {
  result: Promise<unknown>;
  controller: AbortController;
  waiting: number;
}

export function createShare(): Share {
  const running = new Map<string, Running>();

  return {
    async read<T>(key: string, start: (signal: AbortSignal) => Promise<T>, signal?: AbortSignal): Promise<T> {
      signal?.throwIfAborted();
      const joined = running.get(key);
      const controller = joined?.controller ?? new AbortController();
      const entry = joined ?? { result: start(controller.signal), controller, waiting: 0 };
      const release = () => {
        if (running.get(key) === entry) running.delete(key);
      };
      if (!joined) {
        running.set(key, entry);
        entry.result.then(release, release);
      }
      entry.waiting += 1;
      return new Promise<T>((resolve, reject) => {
        const leave = () => {
          reject(signal?.reason);
          entry.waiting -= 1;
          if (entry.waiting > 0) return;
          release();
          controller.abort(signal?.reason);
        };
        const done = () => signal?.removeEventListener("abort", leave);
        signal?.addEventListener("abort", leave, { once: true });
        entry.result.then(
          (value) => (done(), resolve(value as T)),
          (error: unknown) => (done(), reject(error)),
        );
      });
    },
    renew: () => running.clear(),
  };
}
