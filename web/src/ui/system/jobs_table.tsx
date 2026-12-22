/** 工作執行紀錄（新到舊）。 */
import { useState } from "preact/hooks";

import type { JobsQuery } from "../../data";
import jobsContract from "../../../../contracts/jobs.json";
import { JOB_STATES, timeText, TRIGGERS } from "../format/labels";
import type { Services } from "../services";
import { RunLink } from "./run_link";
import { useQuery } from "./use_query";

export const JOB_NAMES: string[] = jobsContract.jobs.map((job) => job.name);

export function JobsTable({ services }: { services: Services }) {
  const [job, setJob] = useState("");
  const [state, setState] = useState("");
  const query: JobsQuery = {
    ...(job && { job }),
    ...(state && { state: state as NonNullable<JobsQuery["state"]> }),
  };
  const { data, error, reload } = useQuery(`jobs:${job}:${state}`, (signal) => services.api.getSystemJobs(query, signal));

  return (
    <section aria-label="工作紀錄">
      <h2>工作紀錄</h2>
      <div class="filters">
        <label>
          工作
          <select value={job} onChange={(e) => setJob(e.currentTarget.value)}>
            <option value="">全部</option>
            {JOB_NAMES.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          狀態
          <select value={state} onChange={(e) => setState(e.currentTarget.value)}>
            <option value="">全部</option>
            {Object.entries(JOB_STATES).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={reload}>
          重新整理
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data && data.runs.length === 0 && <p class="muted">沒有符合的紀錄</p>}
      {data && data.runs.length > 0 && (
        <div class="scroll">
          <table>
            <thead>
              <tr>
                <th>執行紀錄</th>
                <th>工作</th>
                <th>交易日</th>
                <th>狀態</th>
                <th>次數</th>
                <th>觸發</th>
                <th>開始</th>
                <th>結束</th>
                <th>列數</th>
                <th>錯誤分類</th>
                <th>訊息</th>
              </tr>
            </thead>
            <tbody>
              {data.runs.map((run, i) => (
                <tr key={`${run.run_id}-${i}`}>
                  <td>
                    <RunLink runId={run.run_id} />
                  </td>
                  <td>{run.job}</td>
                  <td>{run.trade_date ?? "—"}</td>
                  <td class={`state ${run.state}`}>{JOB_STATES[run.state]}</td>
                  <td>{run.attempt}</td>
                  <td>{run.trigger ? TRIGGERS[run.trigger] : "—"}</td>
                  <td>{timeText(run.started_at)}</td>
                  <td>{timeText(run.finished_at)}</td>
                  <td>{run.rows ?? "—"}</td>
                  <td>{run.error_type ?? "—"}</td>
                  <td class="message">{run.message ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
