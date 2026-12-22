/**
 * 日誌查詢。run_id、分類、等級、筆數由伺服器篩選；契約沒有 job 參數，工作名稱在回傳的結果內篩選。
 * 內容來自上游回應與例外訊息，一律以文字節點呈現。
 */
import { useEffect, useRef, useState } from "preact/hooks";

import type { LogEvent, LogsQuery } from "../../data";
import { timeText } from "../format/labels";
import type { Services } from "../services";
import { JOB_NAMES } from "./jobs_table";
import { useQuery } from "./use_query";

const CATEGORIES = ["scheduler", "ingest", "quality", "serving", "api", "backtest", "shioaji", "audit", "alert"] as const;
const LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] as const;
const LIMITS = [100, 500, 1000];

const context = (event: LogEvent): string =>
  [
    event.symbol && `symbol=${event.symbol}`,
    event.trade_date && `trade_date=${event.trade_date}`,
    event.source && `source=${event.source}`,
    event.rows !== null && event.rows !== undefined && `rows=${event.rows}`,
    event.duration_ms !== null && event.duration_ms !== undefined && `duration_ms=${event.duration_ms}`,
    event.error_type && `error_type=${event.error_type}`,
    event.payload_path && `payload=${event.payload_path}`,
    event.extra && JSON.stringify(event.extra),
  ]
    .filter(Boolean)
    .join(" ");

export function LogsView({ services, runId }: { services: Services; runId: string }) {
  const [category, setCategory] = useState("");
  const [level, setLevel] = useState("");
  const [job, setJob] = useState("");
  const [limit, setLimit] = useState(LIMITS[0] as number);
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    if (runId) section.current?.scrollIntoView({ block: "start" });
  }, [runId]);

  const query: LogsQuery = {
    ...(runId && { run_id: runId }),
    ...(category && { category: category as (typeof CATEGORIES)[number] }),
    ...(level && { level: level as (typeof LEVELS)[number] }),
    limit,
  };
  const { data, error, reload } = useQuery(`logs:${JSON.stringify(query)}`, (signal) => services.api.getSystemLogs(query, signal));
  const events = data?.events.filter((event) => !job || event.job === job) ?? [];
  const setRun = (next: string) => (location.hash = next ? `#/system?run=${encodeURIComponent(next)}` : "#/system");

  const choose = (label: string, value: string, set: (v: string) => void, options: readonly string[]) => (
    <label>
      {label}
      <select value={value} onChange={(e) => set(e.currentTarget.value)}>
        <option value="">全部</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <section aria-label="日誌" ref={section}>
      <h2>日誌</h2>
      <div class="filters">
        <label>
          run_id
          <input type="text" value={runId} onChange={(e) => setRun(e.currentTarget.value.trim())} />
        </label>
        {choose("工作", job, setJob, JOB_NAMES)}
        {choose("分類", category, setCategory, CATEGORIES)}
        {choose("等級", level, setLevel, LEVELS)}
        <label>
          筆數
          <select value={limit} onChange={(e) => setLimit(Number(e.currentTarget.value))}>
            {LIMITS.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={reload}>
          重新整理
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data?.truncated && (
        <p class="badge warn" role="status">
          結果超過 {limit} 筆，已截斷。請縮小條件{job && "（工作篩選只套用在已回傳的這些事件上）"}。
        </p>
      )}
      {data && events.length === 0 && <p class="muted">沒有符合的事件</p>}
      {events.length > 0 && (
        <ol class="log-events" aria-label="日誌事件">
          {events.map((event, i) => (
            <li key={i} class={event.level}>
              <div>
                <time>{timeText(event.ts)}</time>
                <span class="level">{event.level}</span>
                <code>
                  {event.category}/{event.event}
                </code>
                {event.job && <span>{event.job}</span>}
                {event.run_id && event.run_id !== runId && (
                  <a class="run-id" href={`#/system?run=${encodeURIComponent(event.run_id)}`}>
                    {event.run_id}
                  </a>
                )}
                <span class="message">{event.msg}</span>
              </div>
              {context(event) && <div class="muted">{context(event)}</div>}
              {event.exc && (
                <details>
                  <summary>traceback</summary>
                  <pre>{event.exc}</pre>
                </details>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
