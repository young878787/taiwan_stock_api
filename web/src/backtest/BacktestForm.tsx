/** 依 strategies 回應產生的回測表單；送出前檢查，伺服器的 422 也顯示在對應欄位。 */
import type { ComponentChildren } from "preact";

import type { StrategySpec } from "../data";
import {
  ENUM_LABELS,
  PARAM_LABELS,
  paramsForm,
  validate,
  withTemplate,
  type Errors,
  type FormValues,
  type Template,
} from "./form";

export interface BacktestFormProps {
  templates: readonly Template[];
  values: FormValues;
  errors: Errors;
  busy: boolean;
  onChange(values: FormValues): void;
  onErrors(errors: Errors): void;
  onSubmit(spec: StrategySpec, template: Template): void;
}

const CATEGORIES: [FormValues["category"], string][] = [
  ["", "依標的自動判定"],
  ["stock", "股票"],
  ["etf", "ETF"],
  ["etn", "ETN"],
  ["bond_etf", "債券 ETF"],
];

export function BacktestForm({ templates, values, errors, busy, onChange, onErrors, onSubmit }: BacktestFormProps) {
  const template = templates.find((t) => t.id === values.template) ?? (templates[0] as Template);
  const set = (changes: Partial<FormValues>) => onChange({ ...values, ...changes });

  const submit = (event: Event) => {
    event.preventDefault();
    const { spec, errors: found } = validate(values, template);
    onErrors(found);
    if (spec) onSubmit(spec, template);
  };

  const field = (key: string, label: string, control: ComponentChildren) => (
    <label class="bt-field" key={key}>
      <span>{label}</span>
      {control}
      {errors[key] && (
        <span role="alert" class="bt-error">
          {errors[key]}
        </span>
      )}
    </label>
  );
  const input = (key: "symbol" | "start" | "end" | "slippageBps" | "capital", label: string, type: "text" | "date" | "number") =>
    field(
      key,
      label,
      <input
        type={type as "text"} // Preact 依 type 區分屬性型別；此處三種共用同一組屬性
        name={key}
        value={values[key]}
        step={type === "number" ? "any" : undefined}
        aria-invalid={errors[key] !== undefined}
        onInput={(e) => set({ [key]: type === "text" ? e.currentTarget.value.trim().toUpperCase() : e.currentTarget.value })}
      />,
    );

  return (
    <form class="bt-form" onSubmit={submit} noValidate>
      {field(
        "template",
        "策略模板",
        <select
          name="template"
          value={values.template}
          onChange={(e) => {
            const next = templates.find((t) => t.id === e.currentTarget.value);
            if (next) onChange(withTemplate(values, next));
            onErrors({});
          }}
        >
          {templates.map((t) => (
            <option key={t.id} value={t.id}>
              {t.title}
            </option>
          ))}
        </select>,
      )}
      <p class="bt-note bt-wide">{template.description}</p>
      {paramsForm(template.params_schema).fields.map((p) => {
        const key = `params.${p.name}`;
        const current = values.params[p.name] ?? "";
        const update = (text: string) => set({ params: { ...values.params, [p.name]: text } });
        return field(
          key,
          `${PARAM_LABELS[p.name] ?? p.name}（${p.name}）`,
          p.kind === "enum" ? (
            <select name={p.name} value={current} onChange={(e) => update(e.currentTarget.value)}>
              {p.values?.map((option) => (
                <option key={option} value={option}>
                  {ENUM_LABELS[option] ?? option}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="number"
              name={p.name}
              value={current}
              step={p.kind === "integer" ? 1 : "any"}
              min={p.min}
              max={p.max}
              aria-invalid={errors[key] !== undefined}
              onInput={(e) => update(e.currentTarget.value)}
            />
          ),
        );
      })}
      {input("symbol", "股票代碼", "text")}
      {input("start", "起始日", "date")}
      {input("end", "結束日", "date")}
      {field(
        "category",
        "成本類別",
        <select name="category" value={values.category} onChange={(e) => set({ category: e.currentTarget.value as FormValues["category"] })}>
          {CATEGORIES.map(([id, label]) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>,
      )}
      {input("slippageBps", "單邊滑價（基點）", "number")}
      {input("capital", "本金（元，僅換算用）", "number")}
      <div class="bt-wide">
        <button type="submit" class="bt-primary" disabled={busy}>
          {busy ? "回測中…" : "執行回測"}
        </button>
        {errors.form && (
          <p role="alert" class="bt-error">
            {errors.form}
          </p>
        )}
      </div>
    </form>
  );
}
