/**
 * 系統狀態輪詢。燈號只呈現後端的判定；讀不到時一律換成「連不上」，不沿用舊燈號。
 */
import { ApiError, type SystemStatus } from "../../data";

export type StatusState =
  | { kind: "loading" }
  | { kind: "ok"; status: SystemStatus }
  /** code：HTTP 狀態碼；0＝沒有回應。 */
  | { kind: "offline"; code: number };

const TIMEOUT_MS = 10_000;

export function createStatusPoller({
  fetch,
  intervalMs = 30_000,
  onChange,
}: {
  fetch: (signal: AbortSignal) => Promise<SystemStatus>;
  intervalMs?: number;
  onChange: (state: StatusState) => void;
}) {
  let timer: ReturnType<typeof setInterval> | undefined;
  let sequence = 0;
  /** 已採用的最新一次請求序號；比它舊的回應忽略。 */
  let applied = 0;
  let current: StatusState = { kind: "loading" };
  let updated = 0;
  const set = (state: StatusState) => {
    current = state;
    onChange(state);
  };

  const refresh = async (): Promise<void> => {
    const mine = ++sequence;
    // 睡眠或背景節流後，舊燈號不再可信
    if (current.kind === "ok" && Date.now() - updated > intervalMs * 2.5) set({ kind: "loading" });
    const controller = new AbortController();
    let timeout: ReturnType<typeof setTimeout> | undefined;
    const deadline = new Promise<never>((_resolve, reject) => {
      timeout = setTimeout(() => {
        controller.abort();
        reject(new ApiError(0, "逾時", null));
      }, TIMEOUT_MS);
    });
    try {
      const status = await Promise.race([fetch(controller.signal), deadline]);
      if (mine < applied) return;
      applied = mine;
      updated = Date.now();
      set({ kind: "ok", status });
    } catch (error) {
      if (mine < applied) return;
      applied = mine;
      set({ kind: "offline", code: error instanceof ApiError ? error.status : 0 });
    } finally {
      clearTimeout(timeout);
    }
  };

  return {
    refresh,
    start(): void {
      void refresh();
      timer = setInterval(() => void refresh(), intervalMs);
    },
    stop(): void {
      clearInterval(timer);
      applied = Infinity;
    },
  };
}

/** 除權息事件表還沒入庫：圖上沒有標記不代表這檔沒有除權息。狀態讀不到時不下判斷。 */
export const eventsMissing = (state: StatusState): boolean =>
  state.kind === "ok" && !state.status.tables.some(({ table, last_date }) => table === "adj_event" && last_date !== null);
