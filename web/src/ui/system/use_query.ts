/** 系統頁的讀取：條件改變時重讀、定時刷新；失敗時清掉舊資料，不讓過期內容看起來像現況。 */
import { useCallback, useEffect, useState } from "preact/hooks";

import { ApiError } from "../../data";

export interface Query<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
}

const REFRESH_MS = 30_000;

/** key 是查詢條件的指紋；fetcher 只在 key 改變、定時或手動重讀時呼叫。 */
export function useQuery<T>(key: string, fetcher: (signal: AbortSignal) => Promise<T>): Query<T> {
  const [state, setState] = useState<{ key: string; data: T | null; error: string | null }>({ key, data: null, error: null });
  const [generation, setGeneration] = useState(0);
  const reload = useCallback(() => setGeneration((n) => n + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    fetcher(controller.signal).then(
      (data) => !controller.signal.aborted && setState({ key, data, error: null }),
      (error: unknown) => {
        if (controller.signal.aborted) return;
        const status = error instanceof ApiError ? error.status : 0;
        setState({ key, data: null, error: status === 0 ? "無法連線到伺服器" : `讀取失敗（HTTP ${status}）` });
      },
    );
    const timer = setTimeout(reload, REFRESH_MS);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
    // fetcher 每次重繪都是新函式，以 key 代表它
  }, [key, generation]);

  const current = state.key === key;
  return { data: current ? state.data : null, error: current ? state.error : null, reload };
}
