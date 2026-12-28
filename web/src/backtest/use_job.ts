/** 一件工作從送出到結束的畫面狀態；離開頁面只停止輪詢，伺服器上的工作照常跑完。 */
import { useEffect, useRef, useState } from "preact/hooks";

import { ApiError, describeError, untilVisible } from "../data";
import { followJob, type Job, type JobApi } from "./job";

export type Status =
  | { phase: "idle" }
  | { phase: "running"; job: Job | null; cancelling: boolean }
  | { phase: "done"; job: Job }
  | { phase: "error"; message: string };

export type JobControl = ReturnType<typeof useJob>;

/** active：回測頁正在顯示；切到別頁或分頁隱藏時暫停追蹤，回來時補讀。 */
export function useJob(api: JobApi, pollMs?: number, active = true) {
  const [status, setStatus] = useState<Status>({ phase: "idle" });
  const running = useRef<AbortController | null>(null);
  useEffect(() => () => running.current?.abort(), []);
  const showing = useRef(active);
  const resume = useRef<() => void>(() => {});
  useEffect(() => {
    showing.current = active;
    if (active) resume.current();
  }, [active]);
  const shown = async (signal: AbortSignal): Promise<void> => {
    await untilVisible(signal);
    while (!showing.current && !signal.aborted) {
      await new Promise<void>((resolve) => {
        resume.current = resolve;
        signal.addEventListener("abort", () => resolve(), { once: true });
      });
      await untilVisible(signal);
    }
  };

  /** `onInvalid` 收 422 的明細；沒有給就當一般錯誤顯示。 */
  const start = async (first: (signal: AbortSignal) => Promise<Job>, onInvalid?: (detail: readonly unknown[]) => void): Promise<void> => {
    running.current?.abort();
    const controller = new AbortController();
    running.current = controller;
    setStatus({ phase: "running", job: null, cancelling: false });
    try {
      const job = await followJob(api, first, {
        signal: controller.signal,
        shown,
        onUpdate: (next) => setStatus((now) => ({ phase: "running", job: next, cancelling: now.phase === "running" && now.cancelling })),
        ...(pollMs !== undefined && { intervalMs: pollMs }),
      });
      if (job.state === "failed") setStatus({ phase: "error", message: `沒有完成：${job.error?.message ?? "未知原因"}` });
      else setStatus({ phase: "done", job });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (onInvalid && error instanceof ApiError && error.status === 422 && Array.isArray(error.detail)) {
        onInvalid(error.detail);
        setStatus({ phase: "idle" });
      } else setStatus({ phase: "error", message: describeError(error) });
    }
  };

  const cancel = async (): Promise<void> => {
    if (status.phase !== "running" || !status.job) return;
    setStatus({ ...status, cancelling: true });
    // 409：剛好跑完了，輪詢會拿到結果
    await api.cancelBacktest(status.job.job_id).catch((error: unknown) => {
      if (!(error instanceof ApiError && error.status === 409)) setStatus({ phase: "error", message: `取消失敗：${describeError(error)}` });
    });
  };

  return { status, start, cancel };
}
