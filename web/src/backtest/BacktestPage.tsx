/** 回測頁（由應用外殼掛載）：單標的模板回測與 qlab 研究報告兩個分頁。 */
import { useEffect, useRef, useState } from "preact/hooks";

import { createChartPort, type ThemeName } from "../chart";
import { ApiError, type ApiClient, type BacktestJob, type BarsLoader, type StrategySpec } from "../data";
import { BacktestForm } from "./BacktestForm";
import { errorsFromServer, followPreset, initialValues, type Errors, type FormValues, type Preset, type Template } from "./form";
import { describeError, runBacktest, type JobApi } from "./job";
import { ReportsView, type ReportsApi } from "./report/ReportsView";
import { ResultView } from "./ResultView";
import { TradeChart, type CreateChart } from "./TradeChart";
import "./backtest.css";

export type BacktestApi = JobApi & ReportsApi & Pick<ApiClient, "getStrategies">;

export interface BacktestPageProps {
  api: BacktestApi;
  /** K 線用；省略時不顯示 K 線進出場。請給專用的 loader（它只保留最後一次載入）。 */
  loader?: BarsLoader;
  createChart?: CreateChart;
  theme?: ThemeName;
  /** 目前看的標的與預設期間；使用者改過的欄位不再跟著變。 */
  symbol?: string;
  start?: string;
  end?: string;
  /** 工作狀態輪詢間隔（毫秒）。 */
  pollMs?: number;
}

type Status = { phase: "idle" } | { phase: "running"; job: BacktestJob | null } | { phase: "done"; job: BacktestJob } | { phase: "error"; message: string };

const STATE_LABELS: Record<string, string> = { queued: "排隊中", running: "執行中" };

export function BacktestPage({ api, loader, createChart = createChartPort, theme = "light", symbol = "", start = "", end = "", pollMs }: BacktestPageProps) {
  const [tab, setTab] = useState<"run" | "reports">("run");
  const [templates, setTemplates] = useState<Template[] | null>(null);
  const [values, setValues] = useState<FormValues | null>(null);
  const [errors, setErrors] = useState<Errors>({});
  const [status, setStatus] = useState<Status>({ phase: "idle" });
  const [loadError, setLoadError] = useState("");
  const running = useRef<AbortController | null>(null);
  const preset = useRef<Preset>({ symbol, start, end });

  useEffect(() => {
    const controller = new AbortController();
    api.getStrategies(controller.signal).then(
      (response) => {
        setTemplates(response.templates);
        setValues(initialValues(response.templates, preset.current));
      },
      (reason: unknown) => controller.signal.aborted || setLoadError(describeError(reason)),
    );
    return () => controller.abort();
  }, [api]);

  useEffect(() => {
    const last = preset.current;
    const next = { symbol: symbol || last.symbol, start: start || last.start, end: end || last.end };
    preset.current = next;
    setValues((current) => current && followPreset(current, last, next));
  }, [symbol, start, end]);

  // 離開頁面就停止輪詢（伺服器上的工作照常跑完）
  useEffect(() => () => running.current?.abort(), []);

  const submit = async (spec: StrategySpec, template: Template) => {
    running.current?.abort();
    const controller = new AbortController();
    running.current = controller;
    setStatus({ phase: "running", job: null });
    try {
      const job = await runBacktest(api, spec, {
        signal: controller.signal,
        onUpdate: (next) => setStatus({ phase: "running", job: next }),
        ...(pollMs !== undefined && { intervalMs: pollMs }),
      });
      if (job.state === "done") setStatus({ phase: "done", job });
      else setStatus({ phase: "error", message: `回測失敗：${job.error?.message ?? "未知原因"}` });
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 422 && Array.isArray(error.detail)) {
        setErrors(errorsFromServer(error.detail, template));
        setStatus({ phase: "idle" });
      } else {
        setStatus({ phase: "error", message: describeError(error) });
      }
    }
  };

  const tabs: [typeof tab, string][] = [
    ["run", "策略回測"],
    ["reports", "研究報告"],
  ];

  return (
    <div class="bt-root" data-theme={theme}>
      <nav class="bt-tabs" aria-label="回測分頁">
        {tabs.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </nav>
      {tab === "reports" && <ReportsView api={api} />}
      {/* 切分頁時保留表單與結果 */}
      <div hidden={tab !== "run"}>
        {loadError && <p role="alert">無法載入策略模板：{loadError}</p>}
        {templates && values && (
          <BacktestForm
            templates={templates}
            values={values}
            errors={errors}
            busy={status.phase === "running"}
            onChange={setValues}
            onErrors={setErrors}
            onSubmit={(spec, template) => void submit(spec, template)}
          />
        )}
        <div aria-live="polite">
          {status.phase === "running" && <p>回測{STATE_LABELS[status.job?.state ?? ""] ?? "送出中"}…</p>}
          {status.phase === "error" && <p role="alert">{status.message}</p>}
        </div>
        {status.phase === "done" && status.job.result && (
          <>
            <ResultView result={status.job.result} spec={status.job.spec} />
            {loader && <TradeChart result={status.job.result} loader={loader} createChart={createChart} theme={theme} />}
          </>
        )}
      </div>
    </div>
  );
}
