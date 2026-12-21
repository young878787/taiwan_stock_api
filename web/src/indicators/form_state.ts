/**
 * 參數面板的狀態邏輯（無 DOM）。表單是受控元件：`params` 由父層持有，這裡只保存使用者打到一半的文字，
 * 讓「2.」或暫時違反 fast < slow 的輸入不會被覆蓋。
 */

import { checkConstraints, checkParam, describeParams, specOf } from "./catalog";
import type { IndicatorParams, ParamField } from "./types";

export interface FormState {
  /** 目前草稿所對應的指標與參數。 */
  seen: string;
  /** 已送給父層、尚未回傳的指標與參數。 */
  emitted: string | null;
  drafts: Record<string, string>;
}

export interface FormView {
  fields: { field: ParamField; value: string; error: string | null }[];
  /** 跨參數限制的錯誤。 */
  formError: string | null;
}

function keyOf(id: string, params: IndicatorParams): string {
  return JSON.stringify([id, ...describeParams(id).map((f) => params[f.name] ?? f.default)]);
}

export function createFormState(id: string, params: IndicatorParams): FormState {
  return { seen: keyOf(id, params), emitted: null, drafts: {} };
}

/** 依父層傳入值更新狀態；沒有變化時回傳同一個物件。 */
export function syncFormState(state: FormState, id: string, params: IndicatorParams): FormState {
  const key = keyOf(id, params);
  if (key === state.seen) return state;
  if (key === state.emitted) return { seen: key, emitted: null, drafts: state.drafts };
  return createFormState(id, params);
}

/** 每個欄位的顯示文字、解析值與錯誤。 */
function evaluate(state: FormState, id: string, params: IndicatorParams) {
  return describeParams(id).map((field) => {
    const draft = state.drafts[field.name];
    const current = params[field.name] ?? field.default;
    let parsed: number | string = current;
    if (draft !== undefined) {
      if (field.type === "enum") parsed = draft;
      else parsed = draft.trim() === "" ? Number.NaN : Number(draft);
    }
    return { field, value: draft ?? String(current), parsed, error: checkParam(field, parsed) };
  });
}

function candidateOf(rows: ReturnType<typeof evaluate>): IndicatorParams {
  return Object.fromEntries(rows.map((r) => [r.field.name, r.parsed]));
}

export function viewParamsForm(state: FormState, id: string, params: IndicatorParams): FormView {
  const rows = evaluate(state, id, params);
  const violation = rows.every((r) => r.error === null) ? checkConstraints(specOf(id), candidateOf(rows)) : null;
  return {
    fields: rows.map(({ field, value, error }) => ({ field, value, error })),
    formError: violation?.message ?? null,
  };
}

/** 套用一次輸入；全部欄位與限制都合法時，`params` 為要交給 `onChange` 的完整參數，否則 null。 */
export function editParam(
  state: FormState,
  id: string,
  params: IndicatorParams,
  name: string,
  text: string,
): { state: FormState; params: IndicatorParams | null } {
  const next: FormState = { ...state, drafts: { ...state.drafts, [name]: text } };
  const rows = evaluate(next, id, params);
  const candidate = candidateOf(rows);
  const valid = rows.every((r) => r.error === null) && checkConstraints(specOf(id), candidate) === null;
  if (!valid) return { state: next, params: null };
  return { state: { ...next, emitted: keyOf(id, candidate) }, params: candidate };
}
