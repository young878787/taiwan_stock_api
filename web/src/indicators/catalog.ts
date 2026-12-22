/** 指標目錄：直接讀 `contracts/indicators.json`，提供參數預設、驗證、欄位描述與暖機根數。 */

import catalogJson from "../../../contracts/indicators.json";
import {
  type IndicatorCatalog,
  IndicatorParamError,
  type IndicatorParams,
  type IndicatorSpec,
  type ParamField,
  type ParamSpec,
} from "./types";

// JSON 推出的型別是各指標的聯集，無法直接收斂；結構由 tests/contracts 以 indicators.schema.json 保證
export const catalog = catalogJson as unknown as IndicatorCatalog;

export function specOf(id: string): IndicatorSpec {
  const spec = catalog.indicators.find((s) => s.id === id);
  if (!spec) throw new IndicatorParamError("indicatorId", `未知指標：${id}`);
  return spec;
}

export function defaultParams(id: string): IndicatorParams {
  return Object.fromEntries(specOf(id).params.map((p) => [p.name, p.default]));
}

/** 輸出單位是股：畫面換算成張。 */
export const inShares = (spec: IndicatorSpec): boolean => spec.inputs.includes("volume_shares");

/** 畫成柱狀、依正負上色的輸出（MACD 的 OSC）；其餘畫線。 */
export const isBar = (output: string): boolean => output === "hist";

const OPTIONS: Record<string, string> = {
  open: "開盤價",
  high: "最高價",
  low: "最低價",
  close: "收盤價",
  sma: "簡單平均",
  wilder: "Wilder 平滑",
};
/** 選項的中文名。 */
export const optionLabel = (value: string): string => OPTIONS[value] ?? value;

const labelOf = (param: ParamSpec | undefined): string => param?.label ?? param?.name ?? "";

/** 單一參數值的違規說明；合法時回傳 null。 */
export function checkParam(param: ParamSpec, value: unknown): string | null {
  if (param.type === "enum") {
    return typeof value === "string" && param.values.includes(value)
      ? null
      : `${labelOf(param)}必須是 ${param.values.map(optionLabel).join("、")} 之一`;
  }
  const kind = param.type === "integer" ? "整數" : "數值";
  const isKind = param.type === "integer" ? Number.isInteger(value) : Number.isFinite(value);
  return isKind && (value as number) >= param.min && (value as number) <= param.max
    ? null
    : `${labelOf(param)}必須是 ${param.min}～${param.max} 的${kind}`;
}

/** 跨參數限制（目錄的 `constraints`，目前只有 `a < b` 形式）；遇到不認得的寫法直接失敗。 */
export function checkConstraints(
  spec: IndicatorSpec,
  params: IndicatorParams,
): { field: string; message: string } | null {
  for (const rule of spec.constraints ?? []) {
    const match = /^([a-z_][a-z0-9_]*) < ([a-z_][a-z0-9_]*)$/.exec(rule);
    if (!match) throw new Error(`無法解析指標限制：${rule}`);
    const [, left, right] = match as unknown as [string, string, string];
    if (!((params[left] as number) < (params[right] as number))) {
      const [a, b] = [left, right].map((name) => labelOf(spec.params.find((p) => p.name === name)));
      return { field: left, message: `${a}必須小於${b}` };
    }
  }
  return null;
}

/** 以預設值補齊並驗證；違規丟 `IndicatorParamError`。 */
export function validateParams(id: string, params: Record<string, unknown> = {}): IndicatorParams {
  const spec = specOf(id);
  const unknown = Object.keys(params).find((key) => !spec.params.some((p) => p.name === key));
  if (unknown !== undefined) throw new IndicatorParamError(unknown, `${id} 沒有參數 ${unknown}`);

  const merged = defaultParams(id);
  for (const param of spec.params) {
    if (!Object.hasOwn(params, param.name)) continue;
    const value = params[param.name];
    const problem = checkParam(param, value);
    if (problem) throw new IndicatorParamError(param.name, problem);
    merged[param.name] = value as number | string;
  }
  const violation = checkConstraints(spec, merged);
  if (violation) throw new IndicatorParamError(violation.field, violation.message);
  return merged;
}

/** 參數面板用的欄位清單；目錄沒有 step，整數用 1、實數用 0.1。 */
export function describeParams(id: string): ParamField[] {
  return specOf(id).params.map((p) =>
    p.type === "enum" ? { ...p, values: [...p.values] } : { ...p, step: p.type === "integer" ? 1 : 0.1 },
  );
}

/** 暖機運算式的小型解析器：只接受整數與參數名，以 `+`、`-` 串接。 */
export function evaluateWarmup(expression: string, params: Record<string, number | string>): number {
  const fail = (): never => {
    throw new Error(`無法解析暖機運算式：${JSON.stringify(expression)}`);
  };
  const tokens: string[] = expression.match(/[a-z_][a-z0-9_]*|[0-9]+|[+-]/g) ?? [];
  if (tokens.join("") !== expression || tokens.length % 2 === 0) fail();

  const term = (token: string): number => {
    if (/^[0-9]+$/.test(token)) return Number(token);
    const value = Object.hasOwn(params, token) ? params[token] : undefined;
    return typeof value === "number" ? value : fail();
  };
  let total = term(tokens[0] as string);
  for (let i = 1; i < tokens.length; i += 2) {
    const operator = tokens[i];
    if (operator !== "+" && operator !== "-") fail();
    const operand = term(tokens[i + 1] as string);
    total += operator === "+" ? operand : -operand;
  }
  return total;
}

/** 各輸出欄第一個有值的索引（0 起算）。 */
export function warmup(id: string, params?: Record<string, unknown>): Record<string, number> {
  const merged = validateParams(id, params);
  return Object.fromEntries(
    Object.entries(specOf(id).warmup).map(([output, expr]) => [output, evaluateWarmup(expr, merged)]),
  );
}
