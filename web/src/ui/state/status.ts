/**
 * 系統狀態輪詢。燈號只呈現後端的判定；讀不到時一律換成「連不上」，不沿用舊燈號。
 * 分頁隱藏時暫停；回前景、網路恢復與定時撞在一起時只查一次。
 */
import { ApiError, createPolling, type SystemStatus } from "../../data";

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
  let sequence = 0;
  /** 已採用的最新一次請求序號；比它舊的回應忽略。 */
  let applied = 0;
  let current: StatusState = { kind: "loading" };
  let updated = 0;
  const set = (state: StatusState) => {
    current = state;
    onChange(state);
  };

  /** 回傳有沒有讀到。 */
  const load = async (): Promise<boolean> => {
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
      if (mine < applied) return true;
      applied = mine;
      updated = Date.now();
      set({ kind: "ok", status });
      return true;
    } catch (error) {
      if (mine < applied) return false;
      applied = mine;
      set({ kind: "offline", code: error instanceof ApiError ? error.status : 0 });
      return false;
    } finally {
      clearTimeout(timeout);
    }
  };

  const polling = createPolling(load, intervalMs);
  return {
    /** 需要最新狀態；同一輪的其他觸發合併成一次。 */
    check: polling.check,
    /** 不等進行中的那一次，立即重查。 */
    refresh: polling.force,
    start: polling.start,
    stop(): void {
      polling.stop();
      applied = Infinity;
    },
  };
}

/** 除權息事件表還沒入庫：圖上沒有標記不代表這檔沒有除權息。狀態讀不到時不下判斷。 */
export const eventsMissing = (state: StatusState): boolean =>
  state.kind === "ok" && !state.status.tables.some(({ table, last_date }) => table === "adj_event" && last_date !== null);
