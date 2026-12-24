/** 燈號總覽：原因、各表最新日期、各工作最近一次結果。 */
import { JOB_STATES, LIGHTS, REASON_HINTS, tableName, timeText } from "../format/labels";
import type { Services } from "../services";
import { RunLink } from "./run_link";

export function Overview({ services }: { services: Services }) {
  const state = services.status.value;
  if (state.kind !== "ok") {
    return (
      <section aria-label="總覽">
        <h2>總覽</h2>
        <p role="alert">{state.kind === "loading" ? "讀取中…" : "無法連線到伺服器"}</p>
      </section>
    );
  }
  const { status } = state;
  return (
    <section aria-label="總覽">
      <h2>總覽</h2>
      <p class="summary">
        <span class={`light ${status.overall}`}>{LIGHTS[status.overall]}</span>
        <span>心跳 {status.heartbeat_age_s === null ? "—" : `${Math.round(status.heartbeat_age_s)} 秒前`}</span>
        <span>磁碟剩餘 {status.disk_free_gb === null ? "—" : `${status.disk_free_gb.toFixed(1)} GB`}</span>
        <span>資料版本 {status.data_version ?? "—"}</span>
        <span>未解告警 {status.open_alerts}</span>
        <span class="muted">{timeText(status.generated_at)}</span>
      </p>
      {status.reasons.length > 0 && (
        <ul class="reasons" aria-label="燈號原因">
          {status.reasons.map((reason, i) => (
            <li key={i}>
              <span class={`light ${reason.light}`}>{LIGHTS[reason.light]}</span>
              <code>{reason.rule}</code>
              <span>
                {reason.detail}
                {REASON_HINTS[reason.rule] && <span class="muted"> {REASON_HINTS[reason.rule]}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      <div class="tables">
        <table aria-label="資料表">
          <thead>
            <tr>
              <th>資料</th>
              <th>最後日期</th>
              <th>落後交易日</th>
              <th>燈號</th>
            </tr>
          </thead>
          <tbody>
            {status.tables.map((row) => (
              <tr key={row.table}>
                <td>{tableName(row.table)}</td>
                <td>{row.last_date ?? "—"}</td>
                <td>{row.lag_trading_days ?? "—"}</td>
                <td>
                  <span class={`light ${row.light}`}>{LIGHTS[row.light]}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <table aria-label="各工作最近狀態">
          <thead>
            <tr>
              <th>工作</th>
              <th>最近狀態</th>
              <th>執行紀錄</th>
              <th>上次成功</th>
              <th>上次失敗</th>
            </tr>
          </thead>
          <tbody>
            {status.jobs.map((job) => (
              <tr key={job.job}>
                <td>{job.job}</td>
                <td class={`state ${job.last_state ?? ""}`}>{job.last_state ? JOB_STATES[job.last_state] : "—"}</td>
                <td>
                  <RunLink runId={job.last_run_id} />
                </td>
                <td>{timeText(job.last_success_at)}</td>
                <td>{timeText(job.last_failure_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
