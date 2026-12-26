/**
 * 策略表單的狀態邏輯（無 DOM）。積木與參數範圍來自 `GET /api/v2/strategies` 的目錄：新增積木不必改前端。
 * 送出前先在前端檢查，伺服器的 422 再對應回同一個欄位。
 */
import type { BlockParam, StrategyBlock, StrategyCatalog, StrategySpec } from "../../data";

export type BlockKind = StrategyBlock["kind"];
/** 使用者輸入的文字；百分比參數以 % 顯示（契約存比率）。 */
export interface BlockValue {
  block: string;
  params: Record<string, string>;
}

export interface FormValues {
  name: string;
  universe: BlockValue;
  start: string;
  end: string;
  timeframe: "1d" | "1w" | "1mo";
  entry: BlockValue;
  filters: BlockValue[];
  ranking: BlockValue | null;
  exits: BlockValue[];
  maxPositions: string;
  reentry: "after_reset" | "immediate";
  price: "next_open" | "next_close" | "same_close";
  lot: "1" | "1000";
  slippageBps: string;
  /** 模擬漲停買不到、跌停賣不掉。 */
  priceLimits: "off" | "on";
  discount: string;
  minCommission: string;
  category: "" | "stock" | "etf" | "etn" | "bond_etf";
  capital: string;
}

/** 鍵是契約裡的路徑（`entry.params.fast`、`filters.0.block`、`period.start`）；對不上欄位的放 `form`。 */
export type Errors = Record<string, string>;

export const MAX_FILTERS = 8;
export const MAX_EXITS = 12;
const SYMBOL = /^[0-9]{4}[0-9A-Z]{0,2}$/;

/** 單檔 1 股、100 萬元；投組整張、1,000 萬元（計畫書 §8 Q5）。 */
const SINGLE = { maxPositions: "1", lot: "1", capital: "1000000" } as const;
const PORTFOLIO = { maxPositions: "10", lot: "1000", capital: "10000000" } as const;
/** 2008～2012 年的減資事件補不齊，投組預設從這天開始；使用者可以往前拉。 */
const PORTFOLIO_START = "2013-01-01";

export const isSingle = (values: FormValues): boolean => values.universe.block === "symbols";
export const blocksOf = (catalog: StrategyCatalog, kind: BlockKind): StrategyBlock[] => catalog.blocks.filter((b) => b.kind === kind);
export const findBlock = (catalog: StrategyCatalog, kind: BlockKind, id: string): StrategyBlock | undefined =>
  catalog.blocks.find((b) => b.kind === kind && b.id === id);

const clean = (value: number): number => Number(value.toFixed(10));
export const isPercent = (param: BlockParam): boolean => param.unit === "percent";
export const unitOf = (param: BlockParam): string => (isPercent(param) ? "%" : (param.unit ?? ""));
/** 契約的值 → 輸入框的文字。 */
export function toText(param: BlockParam, value: unknown): string {
  if (Array.isArray(value)) return value.join(" ");
  if (isPercent(param) && typeof value === "number") return String(clean(value * 100));
  return String(value ?? "");
}

export const splitSymbols = (text: string): string[] => [...new Set(text.toUpperCase().split(/[\s,，、;；]+/).filter(Boolean))];

/** 輸入框的文字 → 契約的值。 */
export function parseParam(param: BlockParam, text: string): { value: number | string | string[] } | { error: string } {
  if (param.type === "choice") return param.choices?.some((c) => c.value === text) ? { value: text } : { error: "請選擇一個選項" };
  if (param.type === "symbols") {
    const symbols = splitSymbols(text);
    const wrong = symbols.filter((s) => !SYMBOL.test(s));
    if (symbols.length === 0) return { error: "請輸入台股代碼（例：2330、00679B）" };
    if (wrong.length > 0) return { error: `不是台股代碼：${wrong.join("、")}` };
    if (param.max !== null && symbols.length > param.max) return { error: `最多 ${param.max} 檔，目前 ${symbols.length} 檔` };
    return { value: symbols };
  }
  const typed = text.trim() === "" ? Number.NaN : Number(text);
  if (!Number.isFinite(typed)) return { error: "請輸入數字" };
  const value = isPercent(param) ? clean(typed / 100) : typed;
  if (param.type === "int" && !Number.isInteger(value)) return { error: "需為整數" };
  if (param.min !== null && value < param.min) return { error: `不得小於 ${toText(param, param.min)}${unitOf(param)}` };
  if (param.max !== null && value > param.max) return { error: `不得大於 ${toText(param, param.max)}${unitOf(param)}` };
  return { value };
}

export function defaultBlock(catalog: StrategyCatalog, kind: BlockKind, id?: string): BlockValue {
  const block = (id && findBlock(catalog, kind, id)) || blocksOf(catalog, kind)[0];
  if (!block) throw new Error(`積木目錄沒有 ${kind}`);
  return { block: block.id, params: Object.fromEntries(block.params.map((p) => [p.name, toText(p, p.default)])) };
}

/** 由外面帶進來的欄位：目前看的標的、預設期間。 */
export interface Preset {
  symbol: string;
  start: string;
  end: string;
}

export function initialValues(catalog: StrategyCatalog, preset: Preset): FormValues {
  const universe = defaultBlock(catalog, "universe", "symbols");
  if (preset.symbol) universe.params.symbols = preset.symbol;
  return {
    name: "",
    universe,
    start: preset.start,
    end: preset.end,
    timeframe: "1d",
    entry: defaultBlock(catalog, "entry", "ema_cross"),
    filters: [],
    ranking: null,
    exits: [defaultBlock(catalog, "exit", "signal_off")],
    ...SINGLE,
    reentry: "after_reset",
    price: "next_open",
    slippageBps: "0",
    priceLimits: "off",
    discount: "1",
    minCommission: "20",
    category: "",
  };
}

/** 外面的值變了：只更新使用者沒改過的欄位（仍等於上次帶入的值）；新值是空的就不動。 */
export function followPreset(values: FormValues, last: Preset, next: Preset): FormValues {
  const result = { ...values };
  if (isSingle(values) && next.symbol && values.universe.params.symbols === last.symbol) {
    result.universe = { ...values.universe, params: { ...values.universe.params, symbols: next.symbol } };
  }
  if (next.start && values.start === last.start) result.start = next.start;
  if (next.end && values.end === last.end) result.end = next.end;
  return result;
}

/** 換宇宙：單檔與投組的預設資金、交易單位、持股上限與起始日不同；使用者改過的欄位不動。 */
export function withUniverse(values: FormValues, id: string, catalog: StrategyCatalog, preset: Preset): FormValues {
  const next = { ...values, universe: defaultBlock(catalog, "universe", id) };
  if (id === "symbols" && preset.symbol) next.universe.params.symbols = preset.symbol;
  const [from, to] = [isSingle(values), id === "symbols"];
  if (from === to) return next;
  const [before, after] = from ? [SINGLE, PORTFOLIO] : [PORTFOLIO, SINGLE];
  if (values.maxPositions === before.maxPositions) next.maxPositions = after.maxPositions;
  if (values.lot === before.lot) next.lot = after.lot;
  if (values.capital === before.capital) next.capital = after.capital;
  if (from) {
    if (values.start === preset.start) next.start = PORTFOLIO_START;
    next.ranking ??= defaultBlock(catalog, "ranking", "momentum");
  } else if (values.start === PORTFOLIO_START && preset.start) next.start = preset.start;
  return next;
}

/** 已補齊預設值的設定（歷史紀錄）→ 表單；目錄裡已經沒有的積木或參數以預設值代替。 */
export function valuesFromSpec(spec: StrategySpec, catalog: StrategyCatalog): FormValues {
  const call = (kind: BlockKind, given: { block: string; params?: Record<string, unknown> }): BlockValue => {
    const block = findBlock(catalog, kind, given.block);
    if (!block) return defaultBlock(catalog, kind);
    return { block: block.id, params: Object.fromEntries(block.params.map((p) => [p.name, toText(p, given.params?.[p.name] ?? p.default)])) };
  };
  return {
    name: spec.name ?? "",
    universe: call("universe", spec.universe),
    start: spec.period.start,
    end: spec.period.end,
    timeframe: spec.timeframe ?? "1d",
    entry: call("entry", spec.entry),
    filters: (spec.filters ?? []).map((f) => call("filter", f)),
    ranking: spec.ranking ? call("ranking", spec.ranking) : null,
    exits: (spec.exits ?? []).map((e) => call("exit", e)),
    maxPositions: String(spec.portfolio?.max_positions ?? 1),
    reentry: spec.portfolio?.reentry ?? "after_reset",
    price: spec.execution?.price ?? "next_open",
    lot: spec.execution?.lot === 1000 ? "1000" : "1",
    slippageBps: String(spec.execution?.slippage_bps ?? 0),
    priceLimits: spec.execution?.price_limits ? "on" : "off",
    discount: String(spec.cost?.commission_discount ?? 1),
    minCommission: String(spec.cost?.min_commission_twd ?? 20),
    category: spec.cost?.category_override ?? "",
    capital: String(spec.capital_twd ?? 1_000_000),
  };
}

/** 表單用到的每一個積木與它在契約裡的路徑。 */
export function usedBlocks(values: FormValues, catalog: StrategyCatalog): { path: string; value: BlockValue; block: StrategyBlock }[] {
  const all: [string, BlockKind, BlockValue | null][] = [
    ["universe", "universe", values.universe],
    ["entry", "entry", values.entry],
    ...values.filters.map((v, i): [string, BlockKind, BlockValue] => [`filters.${i}`, "filter", v]),
    ["ranking", "ranking", values.ranking],
    ...values.exits.map((v, i): [string, BlockKind, BlockValue] => [`exits.${i}`, "exit", v]),
  ];
  return all.flatMap(([path, kind, value]) => {
    const block = value && findBlock(catalog, kind, value.block);
    return value && block ? [{ path, value, block }] : [];
  });
}

/** 這個成交時點用得上嗎；不行時回傳還沒公布的積木名稱。 */
export function tooLate(values: FormValues, catalog: StrategyCatalog, price: FormValues["price"]): string[] {
  const accepts = catalog.executions.find((e) => e.id === price)?.accepts ?? [];
  return [...new Set(usedBlocks(values, catalog).filter(({ block }) => !accepts.includes(block.available)).map(({ block }) => block.title))];
}

export function validate(values: FormValues, catalog: StrategyCatalog): { spec: StrategySpec | null; errors: Errors } {
  const errors: Errors = {};
  const calls: Record<string, { block: string; params: Record<string, number | string | string[]> }> = {};
  for (const { path, value, block } of usedBlocks(values, catalog)) {
    const params: Record<string, number | string | string[]> = {};
    for (const param of block.params) {
      const parsed = parseParam(param, value.params[param.name] ?? "");
      if ("error" in parsed) errors[`${path}.params.${param.name}`] = parsed.error;
      else params[param.name] = parsed.value;
    }
    const title = (name: string) => block.params.find((p) => p.name === name)?.title ?? name;
    for (const [left = "", right = ""] of block.ordered) {
      const [a, b] = [params[left], params[right]];
      if (typeof a === "number" && typeof b === "number" && a >= b) errors[`${path}.params.${left}`] ??= `${title(left)}須小於${title(right)}`;
    }
    calls[path] = { block: block.id, params };
  }
  values.exits.forEach((exit, i) => {
    if (values.exits.findIndex((e) => e.block === exit.block) < i) errors[`exits.${i}.block`] = "同一種出場條件只能用一次";
    else if (exit.block === "rank_out" && !values.ranking) errors[`exits.${i}.block`] = "「跌出排名」要搭配排名";
  });

  if (!values.start) errors["period.start"] = "請選擇起始日";
  if (!values.end) errors["period.end"] = "請選擇結束日";
  else if (values.start && values.start >= values.end) errors["period.end"] = "結束日必須晚於起始日";
  const number = (path: string, text: string, holds: (v: number) => boolean, message: string): number => {
    const value = text.trim() === "" ? Number.NaN : Number(text);
    if (!holds(value)) errors[path] = message;
    return value;
  };
  const maxPositions = number("portfolio.max_positions", values.maxPositions, (v) => Number.isInteger(v) && v >= 1 && v <= 200, "需為 1～200 的整數");
  const slippage = number("execution.slippage_bps", values.slippageBps, (v) => v >= 0 && v <= 200, "須在 0～200 基點之間");
  const discount = number("cost.commission_discount", values.discount, (v) => v > 0 && v <= 1, "須大於 0、不超過 1（2.8 折填 0.28）");
  const minimum = number("cost.min_commission_twd", values.minCommission, (v) => v >= 0 && v <= 100, "須在 0～100 元之間");
  const capital = number("capital_twd", values.capital, (v) => v >= 1000 && v <= 1e12, "資金至少 1,000 元");
  const late = tooLate(values, catalog, values.price);
  if (late.length > 0) errors["execution.price"] = `「${late.join("、")}」的資料傍晚才公布，最早次日開盤成交`;
  if (Object.keys(errors).length > 0) return { spec: null, errors };

  const list = (prefix: string, count: number) => Array.from({ length: count }, (_, i) => calls[`${prefix}.${i}`] as { block: string });
  const spec: StrategySpec = {
    schema_version: 2,
    name: values.name.trim(),
    universe: calls.universe as { block: string },
    period: { start: values.start, end: values.end },
    timeframe: values.timeframe,
    entry: calls.entry as { block: string },
    filters: list("filters", values.filters.length),
    ranking: calls.ranking ?? null,
    exits: list("exits", values.exits.length),
    portfolio: { max_positions: maxPositions, reentry: values.reentry },
    execution: { price: values.price, lot: values.lot === "1000" ? 1000 : 1, slippage_bps: slippage, price_limits: values.priceLimits === "on" },
    cost: { schedule: "cost_schedule.json@1", commission_discount: discount, min_commission_twd: minimum, category_override: values.category || null },
    capital_twd: capital,
  };
  return { spec, errors };
}

/** 表單上有自己位置可以顯示錯誤的路徑。 */
const FIELDS = [
  "name", "period.start", "period.end", "portfolio.max_positions", "portfolio.reentry", "execution.price", "execution.lot", "execution.slippage_bps",
  "execution.price_limits", "cost.commission_discount", "cost.min_commission_twd", "cost.category_override", "capital_twd",
];

/** 422 的 detail（loc 以 "body" 起頭）→ 欄位錯誤；對不上欄位的併到 form。`base` 是策略在請求裡的位置。 */
export function errorsFromServer(detail: readonly unknown[], values: FormValues, catalog: StrategyCatalog, base = ""): Errors {
  const known = new Set(FIELDS);
  for (const { path, block } of usedBlocks(values, catalog)) {
    known.add(`${path}.block`);
    for (const param of block.params) known.add(`${path}.params.${param.name}`);
  }
  const errors: Errors = {};
  for (const item of detail) {
    const { loc, msg } = item as { loc?: unknown[]; msg?: string };
    let path = (loc ?? []).slice(1).join(".");
    if (base && path.startsWith(`${base}.`)) path = path.slice(base.length + 1);
    const key = known.has(path) ? path : "form";
    errors[key] = errors[key] ? `${errors[key]}；${msg}` : String(msg);
  }
  return errors;
}
