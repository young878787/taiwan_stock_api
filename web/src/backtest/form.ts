/**
 * 回測表單的狀態邏輯（無 DOM）：欄位與限制由 `GET /api/v2/strategies` 的 params_schema 產生，
 * 送出前在前端檢查；伺服器的 422 再對應回欄位。
 */
import type { StrategiesResponse, StrategySpec } from "../data";

export type Template = StrategiesResponse["templates"][number];
export type Category = "stock" | "etf" | "etn" | "bond_etf";

export interface ParamField {
  name: string;
  kind: "integer" | "number" | "enum";
  default: string;
  values?: string[];
  min?: number;
  max?: number;
  exclusiveMin?: number;
  exclusiveMax?: number;
}

export interface ParamsForm {
  fields: ParamField[];
  /** 兩參數間的大小關係（x-constraints）。 */
  constraints: [string, string, string][];
}

export interface FormValues {
  template: string;
  /** 目前模板各參數的輸入文字。 */
  params: Record<string, string>;
  symbol: string;
  start: string;
  end: string;
  /** 空字串＝依 instrument 自動判定。 */
  category: "" | Category;
  slippageBps: string;
  capital: string;
}

/** 鍵：symbol、start、end、slippageBps、capital、params.<名稱>、form。 */
export type Errors = Record<string, string>;

export const PARAM_LABELS: Record<string, string> = {
  fast: "快線根數",
  slow: "慢線根數",
  signal: "訊號線根數",
  rule: "持有條件",
  n: "RSI 根數",
  buy_below: "進場門檻（向上穿越）",
  sell_above: "出場門檻（向上穿越）",
  entry_n: "進場回看根數",
  exit_n: "出場回看根數",
};

export const ENUM_LABELS: Record<string, string> = {
  dif_above_signal: "DIF > 訊號線",
  dif_above_zero: "DIF > 0",
};

interface PropertySchema {
  type?: string;
  enum?: string[];
  default?: unknown;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
}

export function paramsForm(schema: Record<string, unknown>): ParamsForm {
  const properties = (schema.properties ?? {}) as Record<string, PropertySchema>;
  const fields = Object.entries(properties).map(([name, property]): ParamField => {
    const value = String(property.default ?? property.enum?.[0] ?? "");
    if (property.enum) return { name, kind: "enum", default: value, values: property.enum };
    return {
      name,
      kind: property.type === "integer" ? "integer" : "number",
      default: value,
      ...(property.minimum !== undefined && { min: property.minimum }),
      ...(property.maximum !== undefined && { max: property.maximum }),
      ...(property.exclusiveMinimum !== undefined && { exclusiveMin: property.exclusiveMinimum }),
      ...(property.exclusiveMaximum !== undefined && { exclusiveMax: property.exclusiveMaximum }),
    };
  });
  return { fields, constraints: (schema["x-constraints"] ?? []) as [string, string, string][] };
}

const defaultParams = (template: Template): Record<string, string> =>
  Object.fromEntries(paramsForm(template.params_schema).fields.map((f) => [f.name, f.default]));

export function initialValues(templates: readonly Template[], preset: Partial<FormValues> = {}): FormValues {
  const first = templates[0] as Template;
  return {
    template: first.id,
    params: defaultParams(first),
    symbol: "",
    start: "",
    end: "",
    category: "",
    slippageBps: "0",
    capital: "1000000",
    ...preset,
  };
}

/** 由外面帶進來的欄位：目前看的標的、預設期間。 */
export type Preset = Pick<FormValues, "symbol" | "start" | "end">;

/** 外面的值變了：只更新使用者沒改過的欄位（仍等於上次帶入的值）；新值是空的就不動。 */
export function followPreset(values: FormValues, last: Preset, next: Preset): FormValues {
  const changed = (["symbol", "start", "end"] as const).filter((key) => next[key] !== "" && next[key] !== values[key] && values[key] === last[key]);
  return changed.length === 0 ? values : { ...values, ...Object.fromEntries(changed.map((key) => [key, next[key]])) };
}

export const withTemplate = (values: FormValues, template: Template): FormValues => ({
  ...values,
  template: template.id,
  params: defaultParams(template),
});

const toNumber = (text: string): number => (text.trim() === "" ? Number.NaN : Number(text));

function paramError(field: ParamField, text: string): string | null {
  if (field.kind === "enum") return field.values?.includes(text) ? null : "請選擇一個選項";
  const value = toNumber(text);
  if (!Number.isFinite(value)) return "請輸入數字";
  if (field.kind === "integer" && !Number.isInteger(value)) return "需為整數";
  if (field.min !== undefined && value < field.min) return `不得小於 ${field.min}`;
  if (field.max !== undefined && value > field.max) return `不得大於 ${field.max}`;
  if (field.exclusiveMin !== undefined && value <= field.exclusiveMin) return `須大於 ${field.exclusiveMin}`;
  if (field.exclusiveMax !== undefined && value >= field.exclusiveMax) return `須小於 ${field.exclusiveMax}`;
  return null;
}

const HOLDS: Record<string, (a: number, b: number) => boolean> = {
  "<": (a, b) => a < b,
  "<=": (a, b) => a <= b,
};

export function validate(values: FormValues, template: Template): { spec: StrategySpec | null; errors: Errors } {
  const errors: Errors = {};
  const { fields, constraints } = paramsForm(template.params_schema);
  for (const field of fields) {
    const message = paramError(field, values.params[field.name] ?? "");
    if (message) errors[`params.${field.name}`] = message;
  }
  for (const [left, operator, right] of constraints) {
    // 兩邊各自合法才比大小；不認得的運算子留給伺服器檢查
    if (errors[`params.${left}`] || errors[`params.${right}`]) continue;
    const holds = HOLDS[operator];
    if (holds && !holds(toNumber(values.params[left] ?? ""), toNumber(values.params[right] ?? ""))) {
      errors[`params.${left}`] = `${PARAM_LABELS[left] ?? left}須${operator === "<" ? "小於" : "不大於"}${PARAM_LABELS[right] ?? right}`;
    }
  }

  if (!/^[0-9]{4}[0-9A-Z]{0,2}$/.test(values.symbol)) errors.symbol = "請輸入台股代碼（例：2330、00679B）";
  if (!values.start) errors.start = "請選擇起始日";
  if (!values.end) errors.end = "請選擇結束日";
  else if (values.start && values.start > values.end) errors.end = "結束日不得早於起始日";
  const slippage = toNumber(values.slippageBps);
  if (!(slippage >= 0 && slippage <= 200)) errors.slippageBps = "滑價須在 0～200 基點之間";
  const capital = toNumber(values.capital);
  if (!(capital > 0)) errors.capital = "本金須大於 0";
  if (Object.keys(errors).length > 0) return { spec: null, errors };

  const params = Object.fromEntries(
    fields.map((f) => {
      const text = values.params[f.name] as string;
      return [f.name, f.kind === "enum" ? text : Number(text)];
    }),
  );
  const spec = {
    schema_version: 1,
    template: values.template,
    params,
    symbol: values.symbol,
    start: values.start,
    end: values.end,
    cost: { category_override: values.category || null, slippage_bps: slippage },
    initial_capital_twd: capital,
  } as unknown as StrategySpec;
  return { spec, errors };
}

const FIELD_KEYS: Record<string, string> = {
  symbol: "symbol",
  start: "start",
  end: "end",
  slippage_bps: "slippageBps",
  initial_capital_twd: "capital",
};

/** 422 的 detail（loc 以 "body" 起頭）→ 欄位錯誤；對不上欄位的併到 form。 */
export function errorsFromServer(detail: readonly unknown[], template: Template): Errors {
  const names = new Set(paramsForm(template.params_schema).fields.map((f) => f.name));
  const errors: Errors = {};
  for (const item of detail) {
    const { loc, msg } = item as { loc?: unknown[]; msg?: string };
    const last = String(loc?.[loc.length - 1] ?? "");
    const key = names.has(last) ? `params.${last}` : (FIELD_KEYS[last] ?? "form");
    errors[key] = errors[key] ? `${errors[key]}；${msg}` : String(msg);
  }
  return errors;
}
