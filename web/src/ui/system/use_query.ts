/**
 * 系統頁的讀取：條件改變時重讀、定時刷新；失敗時清掉舊資料，不讓過期內容看起來像現況。
 * 分頁隱藏時暫停，回前景補讀；手動與定時撞在一起只讀一次。
 */
import { useCallback, useEffect, useRef, useState } from "preact/hooks";

import { ApiError, createPolling, type Polling } from "../../data";

export interface Query<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
}

const REFRESH_MS = 30_000;

/** key 是查詢條件的指紋；fetcher 只在 key 改變、定時或手動重讀時呼叫。 */
export function useQuery<T>(key: string, fetcher: (signal: AbortSignal) => Promise<T>): Query<T> {
  const [state, setState] = useState<{ key: string; data: T | null; error: string | null }>({ key, data: null, error: null });
  const polling = useRef<Polling | null>(null);
  const reload = useCallback(() => polling.current?.check(), []);

  useEffect(() => {
    const controller = new AbortController();
    const load = async (): Promise<boolean> => {
      try {
        const data = await fetcher(controller.signal);
        if (!controller.signal.aborted) setState({ key, data, error: null });
        return true;
      } catch (error) {
        const status = error instanceof ApiError ? error.status : 0;
        if (!controller.signal.aborted) setState({ key, data: null, error: status === 0 ? "無法連線到伺服器" : `讀取失敗（HTTP ${status}）` });
        return false;
      }
    };
    const mine = createPolling(load, REFRESH_MS);
    polling.current = mine;
    mine.start();
    return () => {
      controller.abort();
      mine.stop();
    };
    // fetcher 每次重繪都是新函式，以 key 代表它
  }, [key]);

  const current = state.key === key;
  return { data: current ? state.data : null, error: current ? state.error : null, reload };
}
