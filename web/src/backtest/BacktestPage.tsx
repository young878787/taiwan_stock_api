/** 回測頁（由應用外殼掛載）：策略回測、參數最佳化、歷史紀錄；切分頁時表單與結果都保留，兩種工作共用同一份策略設定。 */
import { useEffect, useRef, useState } from "preact/hooks";

import { createChartPort, type ThemeName } from "../chart";
import {
  describeError,
  type ApiClient,
  type BacktestResult,
  type BarsLoader,
  type OptimizeSpec,
  type StrategyCatalog,
  type StrategySpec,
} from "../data";
import { errorsFromServer, followPreset, initialValues, validate, valuesFromSpec, type Errors, type FormValues, type Preset } from "./form/spec";
import { FormShell, StrategyFields } from "./form/StrategyForm";
import { HistoryView, type HistoryApi } from "./history/HistoryView";
import type { JobApi } from "./job";
import { JobStatus } from "./JobStatus";
import { OptimizeView, type OptimizeApi } from "./optimize/OptimizeView";
import { candidates, initialSearch, searchFromSpec, type SearchValues } from "./optimize/space";
import { ResultView } from "./result/ResultView";
import type { CreateChart } from "./result/TradeChart";
import type { TradesApi } from "./result/trades";
import { useJob } from "./use_job";
import "./backtest.css";

export type BacktestApi = JobApi & TradesApi & HistoryApi & OptimizeApi & Pick<ApiClient, "getStrategies" | "submitBacktest">;

export interface BacktestPageProps {
  api: BacktestApi;
  /** K 線用；省略時不顯示進出場圖。請給專用的 loader（它只保留最後一次載入）。 */
  loader?: BarsLoader;
  createChart?: CreateChart;
  theme?: ThemeName;
  /** 目前看的標的與預設期間；使用者改過的欄位不再跟著變。 */
  symbol?: string;
  start?: string;
  end?: string;
  /** 工作狀態輪詢間隔（毫秒）。 */
  pollMs?: number;
  /** 這一頁正在顯示；切到別頁時暫停背景讀取。 */
  active?: boolean;
}

type Tab = "run" | "optimize" | "history";
const TABS: [Tab, string][] = [
  ["run", "策略回測"],
  ["optimize", "參數最佳化"],
  ["history", "歷史紀錄"],
];
const HISTORY_MS = 3000;

export function BacktestPage({ api, loader, createChart = createChartPort, theme = "light", symbol = "", start = "", end = "", pollMs, active = true }: BacktestPageProps) {
  const [tab, setTab] = useState<Tab>("run");
  const [catalog, setCatalog] = useState<StrategyCatalog | null>(null);
  const [values, setValues] = useState<FormValues | null>(null);
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState("");
  const preset = useRef<Preset>({ symbol, start, end });
  const backtest = useJob(api, pollMs, active);
  const optimization = useJob(api, pollMs, active);
  const [search, setSearch] = useState<SearchValues>(initialSearch);
  /** 有結果時收起表單，結果才在畫面最上面。 */
  const [setup, setSetup] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    api.getStrategies(controller.signal).then(
      (found) => {
        setCatalog(found);
        setValues(initialValues(found, preset.current));
      },
      (reason: unknown) => controller.signal.aborted || setMessage(`無法載入策略積木：${describeError(reason)}`),
    );
    return () => controller.abort();
  }, [api]);

  useEffect(() => {
    const last = preset.current;
    const next = { symbol: symbol || last.symbol, start: start || last.start, end: end || last.end };
    preset.current = next;
    setValues((current) => current && followPreset(current, last, next));
  }, [symbol, start, end]);

  const submit = () => {
    if (!catalog || !values) return;
    const { spec, errors: found } = validate(values, catalog);
    setErrors(found);
    if (spec) void backtest.start((signal) => api.submitBacktest(spec, signal), (detail) => setErrors(errorsFromServer(detail, values, catalog)));
  };

  /** 用最佳化的一組參數跑完整期間的回測；表單也換成那組設定。 */
  const runSpec = (spec: StrategySpec) => {
    if (!catalog) return;
    setErrors({});
    setValues(valuesFromSpec(spec, catalog));
    setTab("run");
    void backtest.start((signal) => api.submitBacktest(spec, signal));
  };

  /** 從歷史紀錄開啟：表單換成當時的設定；第一版的紀錄沒有結果，只帶入設定。 */
  const open = async (jobId: string): Promise<void> => {
    if (!catalog) return;
    setMessage("");
    try {
      const job = await api.getBacktest(jobId);
      setErrors({});
      if (job.kind === "optimization") {
        const spec = job.spec as OptimizeSpec;
        const restored = valuesFromSpec(spec.base, catalog);
        setValues(restored);
        setSearch(searchFromSpec(spec, candidates(restored, catalog)));
        setTab("optimize");
        await optimization.start(() => Promise.resolve(job));
        return;
      }
      setValues(valuesFromSpec(job.spec as StrategySpec, catalog));
      setSetup(true);
      setTab("run");
      if (job.legacy) setMessage("已帶入舊版紀錄的設定；舊版的結果不顯示，按「執行回測」用新引擎重跑。");
      else await backtest.start(() => Promise.resolve(job));
    } catch (reason) {
      setMessage(`無法開啟這筆紀錄：${describeError(reason)}`);
    }
  };

  const { status } = backtest;
  const done = status.phase === "done" && status.job.result ? status.job : null;
  useEffect(() => setSetup(done === null), [done?.job_id]);
  return (
    <div class="bt-root" data-theme={theme}>
      <nav class="bt-tabs" aria-label="回測分頁">
        {TABS.map(([id, label]) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </nav>
      {message && <p role="status">{message}</p>}
      <div hidden={tab !== "run"}>
        {catalog && values && (
          <details class="bt-setup" open={setup} onToggle={(e) => setSetup(e.currentTarget.open)}>
            <summary>策略設定</summary>
            <FormShell busy={status.phase === "running"} action="執行回測" error={errors.form} onSubmit={submit}>
              {tab === "run" && <StrategyFields catalog={catalog} values={values} errors={errors} preset={preset.current} onChange={setValues} />}
            </FormShell>
          </details>
        )}
        <JobStatus status={status} onCancel={() => void backtest.cancel()} />
        {done && catalog && (
          <ResultView
            key={done.job_id}
            api={api}
            job={done}
            result={done.result as BacktestResult}
            catalog={catalog}
            loader={loader}
            createChart={createChart}
            theme={theme}
          />
        )}
      </div>
      <div hidden={tab !== "optimize"}>
        {catalog && values && (
          <OptimizeView
            api={api}
            active={tab === "optimize"}
            job={optimization}
            catalog={catalog}
            values={values}
            preset={preset.current}
            search={search}
            onValues={setValues}
            onSearch={setSearch}
            onRun={runSpec}
          />
        )}
      </div>
      <div hidden={tab !== "history"}>
        <HistoryView api={api} active={active && tab === "history"} refreshMs={pollMs ?? HISTORY_MS} onOpen={(jobId) => void open(jobId)} />
      </div>
    </div>
  );
}
