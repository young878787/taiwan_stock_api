/** 進行中的工作：排隊位置、進度與取消；失敗時顯示原因。 */
import { describeProgress } from "./job";
import type { Status } from "./use_job";

export function JobStatus({ status, onCancel }: { status: Status; onCancel: () => void }) {
  const progress = status.phase === "running" ? status.job?.progress : null;
  return (
    <div class="bt-status" aria-live="polite">
      {status.phase === "running" && (
        <>
          <span>{status.cancelling ? "取消中…" : describeProgress(status.job)}</span>
          {progress && progress.total > 1 && <progress max={progress.total} value={progress.done} aria-label="進度" />}
          {status.job && (
            <button type="button" disabled={status.cancelling} onClick={onCancel}>
              取消
            </button>
          )}
        </>
      )}
      {status.phase === "error" && (
        <p role="alert" class="bt-error">
          {status.message}
        </p>
      )}
      {status.phase === "done" && status.job.state === "cancelled" && <p>已取消{status.job.result ? "，以下是取消前已完成的部分。" : "。"}</p>}
    </div>
  );
}
