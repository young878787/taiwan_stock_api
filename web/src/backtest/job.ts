/** 送出回測並輪詢到終態（無 DOM）。 */
import { ApiError, type ApiClient, type BacktestJob, type StrategySpec } from "../data";

export type JobApi = Pick<ApiClient, "submitBacktest" | "getBacktest">;

export interface RunOptions {
  signal: AbortSignal;
  onUpdate(job: BacktestJob): void;
  intervalMs?: number;
  sleep?(ms: number, signal: AbortSignal): Promise<void>;
}

/** 連續這麼多次暫時性錯誤後放棄。 */
const MAX_RETRIES = 5;

const aborted = () => new DOMException("已取消", "AbortError");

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

/** 連不上或伺服器錯誤：工作仍在伺服器上跑，值得再問一次。 */
const isTransient = (error: unknown): boolean => error instanceof ApiError && (error.status === 0 || error.status >= 500);

export async function runBacktest(api: JobApi, spec: StrategySpec, options: RunOptions): Promise<BacktestJob> {
  const { signal, onUpdate, intervalMs = 700, sleep = delay } = options;
  let job = await api.submitBacktest(spec, signal);
  onUpdate(job);
  let failures = 0;
  while (job.state === "queued" || job.state === "running") {
    await sleep(intervalMs, signal);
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

export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) return error instanceof Error ? error.message : String(error);
  const detail = typeof error.detail === "string" ? error.detail : "請求內容不合格式";
  if (error.status === 0) return "連不上伺服器";
  if (error.status === 401) return "未授權：請檢查 API token";
  if (error.status === 404 || error.status === 429 || error.status === 503) return detail;
  return `伺服器回應 ${error.status}：${detail}${error.requestId ? `（請求編號 ${error.requestId}）` : ""}`;
}
