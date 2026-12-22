/** 告警清單。訊息一律以文字呈現。 */
import { useState } from "preact/hooks";

import { LIGHTS, timeText } from "../format/labels";
import type { Services } from "../services";
import { RunLink } from "./run_link";
import { useQuery } from "./use_query";

export function AlertsTable({ services }: { services: Services }) {
  const [openOnly, setOpenOnly] = useState(true);
  const { data, error, reload } = useQuery(`alerts:${openOnly}`, (signal) =>
    services.api.getSystemAlerts(openOnly ? { open: true } : {}, signal),
  );
  return (
    <section aria-label="告警">
      <h2>告警</h2>
      <div class="filters">
        <label>
          <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.currentTarget.checked)} />
          只看未解除
        </label>
        <button type="button" onClick={reload}>
          重新整理
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data && data.alerts.length === 0 && <p class="muted">沒有告警</p>}
      {data && data.alerts.length > 0 && (
        <div class="scroll">
          <table>
            <thead>
              <tr>
                <th>燈號</th>
                <th>規則</th>
                <th>訊息</th>
                <th>首次</th>
                <th>最近</th>
                <th>解除</th>
                <th>執行紀錄</th>
              </tr>
            </thead>
            <tbody>
              {data.alerts.map((alert) => (
                <tr key={alert.id}>
                  <td>
                    <span class={`light ${alert.light}`}>{LIGHTS[alert.light]}</span>
                  </td>
                  <td>
                    <code>{alert.rule}</code>
                  </td>
                  <td class="message">{alert.message}</td>
                  <td>{timeText(alert.first_at)}</td>
                  <td>{timeText(alert.last_at)}</td>
                  <td>{timeText(alert.resolved_at)}</td>
                  <td>
                    <RunLink runId={alert.run_id} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
