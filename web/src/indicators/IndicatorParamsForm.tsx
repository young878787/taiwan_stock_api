import { useId, useState } from "preact/hooks";

import { optionLabel } from "./catalog";
import { createFormState, editParam, syncFormState, viewParamsForm } from "./form_state";
import type { IndicatorParams } from "./types";

export interface IndicatorParamsFormProps {
  indicatorId: string;
  /** 目前參數；缺少的欄位顯示目錄預設值。 */
  params: IndicatorParams;
  /** 每次輸入都呼叫：全部欄位與限制都合法時帶完整參數，否則為 null。 */
  onChange: (params: IndicatorParams | null) => void;
}

/** 依指標目錄產生的參數欄位，每次輸入即時驗證。 */
export function IndicatorParamsForm({ indicatorId, params, onChange }: IndicatorParamsFormProps) {
  const uid = useId();
  const [stored, setStored] = useState(() => createFormState(indicatorId, params));
  const state = syncFormState(stored, indicatorId, params);
  if (state !== stored) setStored(state);
  const view = viewParamsForm(state, indicatorId, params);

  const input = (name: string, text: string) => {
    const edit = editParam(state, indicatorId, params, name, text);
    setStored(edit.state);
    onChange(edit.params);
  };

  return (
    <div class="ind-params">
      {view.fields.map(({ field, value, error }, i) => {
        const problem = `${uid}-${field.name}`;
        return (
          <div key={field.name} class="ind-param">
            <label>
              <span>{field.label ?? field.name}</span>
              {field.type === "enum" ? (
                <select name={field.name} autofocus={i === 0} value={value} onChange={(e) => input(field.name, e.currentTarget.value)}>
                  {field.values.map((option) => (
                    <option key={option} value={option}>
                      {optionLabel(option)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="number"
                  name={field.name}
                  autofocus={i === 0}
                  min={field.min}
                  max={field.max}
                  step={field.step}
                  value={value}
                  aria-invalid={error !== null}
                  aria-describedby={error === null ? undefined : problem}
                  onInput={(e) => input(field.name, e.currentTarget.value)}
                />
              )}
            </label>
            {error !== null && (
              <p id={problem} role="alert">
                {error}
              </p>
            )}
          </div>
        );
      })}
      {view.formError !== null && <p role="alert">{view.formError}</p>}
    </div>
  );
}
