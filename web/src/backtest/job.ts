/** 送出工作並輪詢到終態（無 DOM）。回測與最佳化共用。 */
import { ApiError, untilVisible, type ApiClient, type BacktestJob } from "../data";

export type Job = BacktestJob;
export type JobApi = Pick<ApiClient, "getBacktest" | "cancelBacktest">;

export interface FollowOptions {
  signal: AbortSignal;
  onUpdate(job: Job): void;
  intervalMs?: number;
  sleep?(ms: number, signal: AbortSignal): Promise<void>;
  /** 畫面看不到時等到看得到（或取消）才繼續問；工作在伺服器上照常跑。 */
  shown?(signal: AbortSignal): Promise<void>;
}

/** 連續這麼多次暫時性錯誤後放棄。 */
const MAX_RETRIES = 5;

const aborted = () => new DOMException("已取消", "AbortError");
export const isActive = (state: Job["state"]): boolean => state === "queued" || state === "running";

function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(aborted());
    const stop = () => {
      clearTimeout(timer);
      reject(aborted());
    };
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    }, ms);
    signal.addEventListener("abort", stop, { once: true });
  });
}

/** 連不上或伺服器錯誤：工作仍在回測服務上跑，值得再問一次。 */
const isTransient = (error: unknown): boolean => error instanceof ApiError && (error.status === 0 || error.status >= 500);

/** `first` 取得第一次的狀態：送出新工作，或接著看一件已經在跑的。 */
export async function followJob(
  api: Pick<JobApi, "getBacktest">,
  first: (signal: AbortSignal) => Promise<Job>,
  options: FollowOptions,
): Promise<Job> {
  const { signal, onUpdate, intervalMs = 700, sleep = delay, shown = untilVisible } = options;
  let job = await first(signal);
  if (signal.aborted) throw aborted();
  onUpdate(job);
  let failures = 0;
  while (isActive(job.state)) {
    await sleep(intervalMs, signal);
    await shown(signal);
    if (signal.aborted) throw aborted();
    try {
      job = await api.getBacktest(job.job_id, signal);
    } catch (error) {
      if (!isTransient(error) || ++failures > MAX_RETRIES) throw error;
      continue;
    }
    failures = 0;
    onUpdate(job);
  }
  return job;
}

/** 進行中的一句話。 */
export function describeProgress(job: Job | null): string {
  if (!job) return "送出中…";
  if (job.state === "queued") return job.queue_position ? `排隊中，前面還有 ${job.queue_position} 件` : "排隊中，下一件就是這件";
  const { progress } = job;
  if (!progress) return "準備資料中…";
  return progress.total > 1 ? `${progress.label}（${progress.done.toLocaleString("en-US")}／${progress.total.toLocaleString("en-US")}）` : progress.label;
}
