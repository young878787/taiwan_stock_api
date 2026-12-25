/** 參數最佳化分頁：策略設定（與回測共用）、搜尋設定、進度與結果。 */
import { useEffect, useState } from "preact/hooks";

import type { ApiClient, OptimizeResult, OptimizeSpec, StrategyCatalog, StrategySpecV2 } from "../../data";
import type { Errors, FormValues, Preset } from "../form/spec";
import { FormShell, StrategyFields } from "../form/StrategyForm";
import { JobStatus } from "../JobStatus";
import type { JobControl } from "../use_job";
import { OptimizeResultView } from "./OptimizeResultView";
import { SearchForm } from "./SearchForm";
import { applyParams, searchErrors, validateSearch, type SearchValues } from "./space";

export type OptimizeApi = Pick<ApiClient, "submitOptimization">;

interface Props {
  api: OptimizeApi;
  /** 分頁看得到時才畫表單：策略欄位和回測分頁是同一份，不要同時存在兩份。 */
  active: boolean;
  job: JobControl;
  catalog: StrategyCatalog;
  values: FormValues;
  preset: Preset;
  search: SearchValues;
  onValues(values: FormValues): void;
  onSearch(search: SearchValues): void;
  /** 用這份設定跑一般回測。 */
  onRun(spec: StrategySpecV2): void;
}

export function OptimizeView({ api, active, job, catalog, values, preset, search, onValues, onSearch, onRun }: Props) {
  const [errors, setErrors] = useState<Errors>({});
  const [setup, setSetup] = useState(true);
  const { status } = job;
  const done = status.phase === "done" && status.job.result ? status.job : null;
  // 有結果時收起表單，結果才在畫面最上面
  useEffect(() => setSetup(done === null), [done?.job_id]);

  const submit = () => {
    const { spec, errors: found } = validateSearch(values, search, catalog);
    setErrors(found);
    if (spec) void job.start((signal) => api.submitOptimization(spec, signal), (detail) => setErrors(searchErrors(detail, spec, values, catalog)));
  };

  return (
    <>
      <details class="bt-setup" open={setup} onToggle={(e) => setSetup(e.currentTarget.open)}>
        <summary>最佳化設定</summary>
        <FormShell busy={status.phase === "running"} action="開始最佳化" error={errors.form} onSubmit={submit}>
          {active && (
            <>
              <StrategyFields catalog={catalog} values={values} errors={errors} preset={preset} onChange={onValues} />
              <SearchForm catalog={catalog} values={values} search={search} errors={errors} onChange={onSearch} />
            </>
          )}
        </FormShell>
      </details>
      <JobStatus status={status} onCancel={() => void job.cancel()} />
      {done && (
        <OptimizeResultView
          key={done.job_id}
          name={done.name}
          result={done.result as OptimizeResult}
          catalog={catalog}
          onRun={(params) => onRun(applyParams((done.spec as OptimizeSpec).base, params))}
        />
      )}
    </>
  );
}
