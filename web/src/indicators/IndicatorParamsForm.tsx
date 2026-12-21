import { useState } from "preact/hooks";

import { createFormState, editParam, syncFormState, viewParamsForm } from "./form_state";
import type { IndicatorParams } from "./types";

export interface IndicatorParamsFormProps {
  indicatorId: string;
  /** 目前參數；缺少的欄位顯示目錄預設值。 */
  params: IndicatorParams;
  /** 只在全部欄位與限制都合法時呼叫，帶完整參數。 */
  onChange: (params: IndicatorParams) => void;
}

/** 依指標目錄產生的參數面板，每次輸入即時驗證。 */
export function IndicatorParamsForm({ indicatorId, params, onChange }: IndicatorParamsFormProps) {
  const [stored, setStored] = useState(() => createFormState(indicatorId, params));
  const state = syncFormState(stored, indicatorId, params);
  if (state !== stored) setStored(state);
  const view = viewParamsForm(state, indicatorId, params);

  const input = (name: string, text: string) => {
    const edit = editParam(state, indicatorId, params, name, text);
    setStored(edit.state);
    if (edit.params) onChange(edit.params);
  };

  return (
    <fieldset class="indicator-params">
      {view.fields.map(({ field, value, error }) => (
        <label key={`${indicatorId}.${field.name}`}>
          <span>{field.name}</span>
          {field.type === "enum" ? (
            <select name={field.name} value={value} onInput={(e) => input(field.name, e.currentTarget.value)}>
              {field.values.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="number"
              name={field.name}
              min={field.min}
              max={field.max}
              step={field.step}
              value={value}
              aria-invalid={error !== null}
              onInput={(e) => input(field.name, e.currentTarget.value)}
            />
          )}
          {error !== null && <span role="alert">{error}</span>}
        </label>
      ))}
      {view.formError !== null && <p role="alert">{view.formError}</p>}
    </fieldset>
  );
}
