/** 策略表單：積木與參數依目錄產生；策略回測與參數最佳化共用同一份設定。 */
import type { ComponentChildren } from "preact";

import type { StrategyCatalog } from "../../data";
import { BlockEditor, SelectField, TextField } from "./fields";
import { blocksOf, defaultBlock, MAX_EXITS, MAX_FILTERS, tooLate, withUniverse, type BlockValue, type Errors, type FormValues, type Preset } from "./spec";

export interface StrategyFormProps {
  catalog: StrategyCatalog;
  values: FormValues;
  errors: Errors;
  preset: Preset;
  onChange(values: FormValues): void;
}

const TIMEFRAMES = [
  { value: "1d", title: "日 K" },
  { value: "1w", title: "週 K" },
  { value: "1mo", title: "月 K" },
] as const;
const CATEGORIES = [
  { value: "", title: "依各檔類別自動判定" },
  { value: "stock", title: "全部以股票計" },
  { value: "etf", title: "全部以 ETF 計" },
  { value: "etn", title: "全部以 ETN 計" },
  { value: "bond_etf", title: "全部以債券 ETF 計" },
] as const;

function Group({ title, note, children }: { title: string; note?: string; children: ComponentChildren }) {
  return (
    <fieldset class="bt-group">
      <legend>{title}</legend>
      {note && <p class="bt-note">{note}</p>}
      {children}
    </fieldset>
  );
}

export function StrategyFields({ catalog, values, errors, preset, onChange }: StrategyFormProps) {
  const set = (changes: Partial<FormValues>) => onChange({ ...values, ...changes });
  const shared = { catalog, errors };
  const exitIds = values.exits.map((e) => e.block);
  const nextExit = blocksOf(catalog, "exit").find((b) => !exitIds.includes(b.id));

  const list = (key: "filters" | "exits", kind: "filter" | "exit", label: string) =>
    values[key].map((value, i) => (
      <BlockEditor
        key={i}
        {...shared}
        kind={kind}
        path={`${key}.${i}`}
        label={label}
        value={value}
        taken={kind === "exit" ? exitIds : []}
        onChange={(next: BlockValue) => set({ [key]: values[key].map((v, at) => (at === i ? next : v)) })}
        onRemove={() => set({ [key]: values[key].filter((_, at) => at !== i) })}
      />
    ));

  return (
    <>
      <Group title="標的與期間">
        <BlockEditor
          {...shared}
          kind="universe"
          path="universe"
          label="宇宙"
          value={values.universe}
          onChange={(next) => (next.block === values.universe.block ? set({ universe: next }) : onChange(withUniverse(values, next.block, catalog, preset)))}
        />
        <div class="bt-grid">
          <TextField label="起始日" type="date" value={values.start} error={errors["period.start"]} onInput={(start) => set({ start })} />
          <TextField label="結束日" type="date" value={values.end} error={errors["period.end"]} onInput={(end) => set({ end })} />
          <SelectField label="進場訊號週期" value={values.timeframe} options={TIMEFRAMES} onSelect={(timeframe) => set({ timeframe })} />
        </div>
      </Group>
      <Group title="進場">
        <BlockEditor {...shared} kind="entry" path="entry" label="進場條件" value={values.entry} onChange={(entry) => set({ entry })} />
      </Group>
      <Group title="過濾" note="全部成立才買；不加也可以。">
        {list("filters", "filter", "過濾條件")}
        {values.filters.length < MAX_FILTERS && (
          <button type="button" onClick={() => set({ filters: [...values.filters, defaultBlock(catalog, "filter", "min_turnover")] })}>
            加過濾條件
          </button>
        )}
      </Group>
      <Group title="排名" note="同一天符合的比空位多時，先買誰。">
        {values.ranking ? (
          <BlockEditor
            {...shared}
            kind="ranking"
            path="ranking"
            label="排名依據"
            value={values.ranking}
            onChange={(ranking) => set({ ranking })}
            onRemove={() => set({ ranking: null })}
          />
        ) : (
          <button type="button" onClick={() => set({ ranking: defaultBlock(catalog, "ranking", "momentum") })}>
            加排名（目前依代碼順序）
          </button>
        )}
      </Group>
      <Group title="出場" note="任一成立就賣；一個都不加就抱到期末。">
        {list("exits", "exit", "出場條件")}
        {nextExit && values.exits.length < MAX_EXITS && (
          <button type="button" onClick={() => set({ exits: [...values.exits, defaultBlock(catalog, "exit", nextExit.id)] })}>
            加出場條件
          </button>
        )}
      </Group>
      <Group title="部位、成交與成本">
        <div class="bt-grid">
          <TextField label="期初資金（元）" value={values.capital} error={errors.capital_twd} onInput={(capital) => set({ capital })} />
          <TextField
            label="最多同時持有（檔）"
            value={values.maxPositions}
            error={errors["portfolio.max_positions"]}
            hint="每檔金額＝成交當時的權益 ÷ 這個數字"
            onInput={(maxPositions) => set({ maxPositions })}
          />
          <SelectField
            label="交易單位"
            value={values.lot}
            options={[
              { value: "1", title: "1 股（零股）" },
              { value: "1000", title: "1,000 股（整張）" },
            ]}
            onSelect={(lot) => set({ lot })}
          />
          <SelectField
            label="停損停利後再進場"
            value={values.reentry}
            error={errors["portfolio.reentry"]}
            options={[
              { value: "after_reset", title: "進場條件要先消失過" },
              { value: "immediate", title: "條件還在就能再買" },
            ]}
            onSelect={(reentry) => set({ reentry })}
          />
          <SelectField
            label="成交時點"
            value={values.price}
            error={errors["execution.price"]}
            options={catalog.executions.map((e) => ({ value: e.id, title: e.title, disabled: e.id !== values.price && tooLate(values, catalog, e.id).length > 0 }))}
            onSelect={(price) => set({ price })}
          />
          <TextField
            label="單邊滑價（基點）"
            value={values.slippageBps}
            error={errors["execution.slippage_bps"]}
            hint="1 基點＝0.01%；買進加、賣出減"
            onInput={(slippageBps) => set({ slippageBps })}
          />
          <SelectField
            label="漲跌停"
            value={values.priceLimits}
            error={errors["execution.price_limits"]}
            options={[
              { value: "off", title: "不模擬：觸發就成交" },
              { value: "on", title: "模擬：漲停不買、跌停延後賣" },
            ]}
            onSelect={(priceLimits) => set({ priceLimits })}
          />
          <TextField label="手續費折數（2.8 折填 0.28）" value={values.discount} error={errors["cost.commission_discount"]} onInput={(discount) => set({ discount })} />
          <TextField label="最低手續費（元）" value={values.minCommission} error={errors["cost.min_commission_twd"]} onInput={(minCommission) => set({ minCommission })} />
          <SelectField label="證交稅類別" value={values.category} options={CATEGORIES} onSelect={(category) => set({ category })} />
        </div>
      </Group>
    </>
  );
}

interface ShellProps {
  busy: boolean;
  action: string;
  /** 對不上欄位的錯誤。 */
  error: string | undefined;
  onSubmit(): void;
  children: ComponentChildren;
}

export function FormShell({ busy, action, error, onSubmit, children }: ShellProps) {
  return (
    <form
      class="bt-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      {children}
      {error && (
        <p role="alert" class="bt-error">
          {error}
        </p>
      )}
      <button type="submit" class="bt-primary" disabled={busy}>
        {busy ? "執行中…" : action}
      </button>
    </form>
  );
}
