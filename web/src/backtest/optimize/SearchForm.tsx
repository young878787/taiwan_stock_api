/** 要搜尋哪些參數、目標、條件與驗證方式。策略本身沿用回測表單。 */
import { useState } from "preact/hooks";

import type { StrategyCatalog } from "../../data";
import { Field, SelectField, TextField } from "../form/fields";
import { unitOf, type Errors, type FormValues } from "../form/spec";
import { candidates, combinations, expand, liveAxes, MAX_AXES, OBJECTIVES, suggest, type AxisValues, type SearchValues } from "./space";

interface Props {
  catalog: StrategyCatalog;
  values: FormValues;
  search: SearchValues;
  errors: Errors;
  onChange(search: SearchValues): void;
}

export function SearchForm({ catalog, values, search, errors, onChange }: Props) {
  const options = candidates(values, catalog);
  const live = liveAxes(search, options);
  const free = options.filter((o) => !live.some(({ option }) => option.path === o.path));
  const [picked, setPicked] = useState("");
  const next = free.find((o) => o.path === picked) ?? free[0];
  const set = (changes: Partial<SearchValues>) => onChange({ ...search, ...changes });
  const edit = (path: string, change: Partial<AxisValues>) => set({ axes: live.map(({ axis }) => (axis.path === path ? { ...axis, ...change } : axis)) });
  const total = combinations(search, options);
  const limit = Number(search.maxTrials);
  const running = total === null ? null : search.method === "random" ? Math.min(total, limit) : total;
  const text = (key: "maxTrials" | "seed" | "minTrades" | "maxDrawdown" | "holdoutYears" | "trainYears" | "testYears", label: string, hint: string) => (
    <TextField label={label} value={search[key]} error={errors[`search.${key}`]} hint={hint} onInput={(value) => set({ [key]: value })} />
  );

  return (
    <>
      <fieldset class="bt-group">
        <legend>要搜尋的參數</legend>
        <p class="bt-note">沒有列出的參數固定用上面策略設定的值。參數越多、試越多組，越容易挑到只是運氣好的組合。</p>
        {live.map(({ axis, option }) => {
          const found = expand(axis, option.param);
          const unit = unitOf(option.param);
          return (
            <div key={axis.path} class="bt-block" role="group" aria-label={option.title}>
              <b>{option.title}</b>
              {option.param.type === "choice" ? (
                <p class="bt-note">試全部選項：{option.param.choices?.map((c) => c.title).join("、")}</p>
              ) : (
                <div class="bt-grid">
                  {(["from", "to", "step"] as const).map((part) => (
                    <TextField
                      key={part}
                      label={`${{ from: "起點", to: "終點", step: "間距" }[part]}${unit && `（${unit}）`}`}
                      value={axis[part]}
                      onInput={(value) => edit(axis.path, { [part]: value })}
                    />
                  ))}
                </div>
              )}
              {errors[`axis.${axis.path}`] && (
                <p role="alert" class="bt-error">
                  {errors[`axis.${axis.path}`]}
                </p>
              )}
              <div class="bt-toolbar">
                <span class="bt-note">{"error" in found ? found.error : `${found.values.length} 個值`}</span>
                <button
                  type="button"
                  aria-label={`不搜尋${option.title}`}
                  onClick={() => set({ axes: live.filter((l) => l.axis.path !== axis.path).map((l) => l.axis) })}
                >
                  移除
                </button>
              </div>
            </div>
          );
        })}
        {next && live.length < MAX_AXES && (
          <div class="bt-toolbar">
            <select aria-label="可搜尋的參數" value={next.path} onChange={(e) => setPicked(e.currentTarget.value)}>
              {free.map((o) => (
                <option key={o.path} value={o.path}>
                  {o.title}
                </option>
              ))}
            </select>
            <button type="button" onClick={() => set({ axes: [...live.map(({ axis }) => axis), suggest(next)] })}>
              加入搜尋
            </button>
          </div>
        )}
        <p aria-live="polite">
          {live.length === 0
            ? "還沒有選參數。"
            : running === null || total === null
              ? "範圍填好後顯示組合數。"
              : `共 ${total.toLocaleString("en-US")} 組${running < total ? `，隨機抽 ${running.toLocaleString("en-US")} 組` : ""}。`}
        </p>
      </fieldset>
      <fieldset class="bt-group">
        <legend>目標與條件</legend>
        <div class="bt-grid">
          <SelectField label="目標" value={search.objective} options={OBJECTIVES} onSelect={(objective) => set({ objective })} />
          {text("minTrades", "最少完整交易（筆）", "筆數太少的組合不列入最佳；搜尋期與滾動驗證的每段訓練期都要符合")}
          {text("maxDrawdown", "最大回撤上限（%，可留空）", "回撤超過的組合不列入最佳")}
          <SelectField
            label="搜尋方式"
            value={search.method}
            options={[
              { value: "grid", title: "全部組合" },
              { value: "random", title: "隨機抽樣" },
            ]}
            onSelect={(method) => set({ method })}
          />
          {text("maxTrials", "組數上限", "最多 5,000 組")}
          {search.method === "random" && text("seed", "隨機種子", "同一個種子會抽到同樣的組合")}
        </div>
      </fieldset>
      <fieldset class="bt-group">
        <legend>樣本外驗證</legend>
        <p class="bt-note">保留期完全不參與挑選，只用來檢查最佳組合；滾動驗證是用前幾年挑參數、測下一年，逐年往後推。</p>
        <div class="bt-grid">
          {text("holdoutYears", "保留最後幾年", "0＝不保留，結果就沒有樣本外驗證")}
          <Field label="滾動驗證">
            <select value={search.walkForward ? "yes" : "no"} onChange={(e) => set({ walkForward: e.currentTarget.value === "yes" })}>
              <option value="yes">要做</option>
              <option value="no">不做</option>
            </select>
          </Field>
          {search.walkForward && text("trainYears", "每段訓練幾年", "用這幾年挑參數")}
          {search.walkForward && text("testYears", "每段測試幾年", "接著測這幾年，再往後推")}
        </div>
      </fieldset>
    </>
  );
}
