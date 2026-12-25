/** 表單的共用欄位：標籤、控制項與錯誤訊息，錯誤以契約路徑對應。 */
import type { ComponentChildren } from "preact";

import type { BlockParam, StrategyCatalog } from "../../data";
import { blocksOf, defaultBlock, findBlock, unitOf, type BlockKind, type BlockValue, type Errors } from "./spec";

export function Field({ label, error, wide, children }: { label: string; error?: string | undefined; wide?: boolean; children: ComponentChildren }) {
  return (
    <label class={wide ? "bt-field bt-wide" : "bt-field"}>
      <span>{label}</span>
      {children}
      {error && (
        <span role="alert" class="bt-error">
          {error}
        </span>
      )}
    </label>
  );
}

interface TextProps {
  label: string;
  value: string;
  error?: string | undefined;
  type?: "text" | "date" | "number";
  hint?: string;
  onInput(value: string): void;
}

export function TextField({ label, value, error, type = "number", hint, onInput }: TextProps) {
  return (
    <Field label={label} error={error}>
      <input
        type={type as "text"} // Preact 依 type 區分屬性型別；此處三種共用同一組屬性
        value={value}
        title={hint}
        step={type === "number" ? "any" : undefined}
        aria-invalid={error !== undefined}
        onInput={(e) => onInput(e.currentTarget.value)}
      />
    </Field>
  );
}

interface SelectProps<T extends string> {
  label: string;
  value: T;
  options: readonly { value: T; title: string; disabled?: boolean }[];
  error?: string | undefined;
  onSelect(value: T): void;
}

export function SelectField<T extends string>({ label, value, options, error, onSelect }: SelectProps<T>) {
  return (
    <Field label={label} error={error}>
      <select value={value} aria-invalid={error !== undefined} onChange={(e) => onSelect(e.currentTarget.value as T)}>
        {options.map((option) => (
          <option key={option.value} value={option.value} disabled={option.disabled}>
            {option.title}
          </option>
        ))}
      </select>
    </Field>
  );
}

function ParamField({ param, value, error, onInput }: { param: BlockParam; value: string; error: string | undefined; onInput: (value: string) => void }) {
  if (param.type === "choice") {
    return <SelectField label={param.title} value={value} options={param.choices ?? []} error={error} onSelect={onInput} />;
  }
  if (param.type === "symbols") return <TextField label={`${param.title}（可填多檔，以空白或逗號分隔）`} type="text" value={value} error={error} onInput={onInput} />;
  const unit = unitOf(param);
  return <TextField label={unit ? `${param.title}（${unit}）` : param.title} value={value} error={error} hint={param.description} onInput={onInput} />;
}

interface BlockProps {
  catalog: StrategyCatalog;
  kind: BlockKind;
  /** 契約裡的路徑，例 `filters.0`。 */
  path: string;
  label: string;
  value: BlockValue;
  errors: Errors;
  /** 已經用掉、不能再選的積木。 */
  taken?: readonly string[];
  onChange(value: BlockValue): void;
  onRemove?(): void;
}

/** 一個積木：選哪一種，再依目錄列出它的參數。 */
export function BlockEditor({ catalog, kind, path, label, value, errors, taken = [], onChange, onRemove }: BlockProps) {
  const block = findBlock(catalog, kind, value.block);
  if (!block) return null;
  const options = blocksOf(catalog, kind).map((b) => ({ value: b.id, title: b.title, disabled: b.id !== value.block && taken.includes(b.id) }));
  return (
    <div class="bt-block">
      <div class="bt-grid">
        <SelectField label={label} value={value.block} options={options} error={errors[`${path}.block`]} onSelect={(id) => onChange(defaultBlock(catalog, kind, id))} />
        {block.params.map((param) => (
          <ParamField
            key={param.name}
            param={param}
            value={value.params[param.name] ?? ""}
            error={errors[`${path}.params.${param.name}`]}
            onInput={(text) => onChange({ ...value, params: { ...value.params, [param.name]: text } })}
          />
        ))}
        {onRemove && (
          <button type="button" class="bt-remove" aria-label={`移除${label}「${block.title}」`} onClick={onRemove}>
            移除
          </button>
        )}
      </div>
      <p class="bt-note">{block.description}</p>
    </div>
  );
}
