/** 最佳化表單的狀態邏輯（無 DOM）：可搜尋的參數、範圍展開、送出前檢查、把一組參數填回策略。 */
import type { BlockParam, OptimizeSpec, StrategyCatalog, StrategySpecV2 } from "../../data";
import { errorsFromServer, isPercent, toText, unitOf, usedBlocks, validate, type Errors, type FormValues } from "../form/spec";

export type Objective = NonNullable<OptimizeSpec["objective"]>;
export type Scalar = number | string | boolean;
/** 數值參數的範圍，單位同輸入框（百分比以 % 輸入）；選項參數一律試全部選項，不用填。 */
export interface AxisValues {
  path: string;
  from: string;
  to: string;
  step: string;
}

export interface SearchValues {
  axes: AxisValues[];
  method: "grid" | "random";
  maxTrials: string;
  seed: string;
  objective: Objective;
  minTrades: string;
  /** 空白＝不限；以 % 輸入。 */
  maxDrawdown: string;
  holdoutYears: string;
  walkForward: boolean;
  trainYears: string;
  testYears: string;
}

export const OBJECTIVES: { value: Objective; title: string }[] = [
  { value: "sharpe", title: "Sharpe" },
  { value: "annual_return", title: "年化報酬" },
  { value: "calmar", title: "Calmar（年化 ÷ 最大回撤）" },
  { value: "sortino", title: "Sortino" },
  { value: "profit_factor", title: "獲利因子" },
];

export const initialSearch = (): SearchValues => ({
  axes: [],
  method: "grid",
  maxTrials: "1000",
  seed: "1",
  objective: "sharpe",
  minTrades: "30",
  maxDrawdown: "",
  holdoutYears: "2",
  walkForward: true,
  trainYears: "5",
  testYears: "1",
});

export const MAX_AXES = 6;
const MAX_VALUES = 200;
const POSITIONS = "portfolio.max_positions";
/** 持股上限不是積木，自己給一份參數定義。 */
const POSITIONS_PARAM: BlockParam = {
  name: "max_positions", title: "最多同時持有", type: "int", default: 10, min: 1, max: 200, step: 1, unit: "檔", choices: null, description: "",
};
const PLACES: Record<string, string> = { universe: "宇宙", entry: "進場", filters: "過濾", ranking: "排名", exits: "出場" };

/** 目前的策略裡可以搜尋的參數；`path` 是最佳化契約的寫法（`entry.fast`、`exits.1.pct`）。 */
export interface Candidate {
  path: string;
  title: string;
  param: BlockParam;
  /** 表單上目前的值。 */
  text: string;
}

export function candidates(values: FormValues, catalog: StrategyCatalog): Candidate[] {
  const blocks = usedBlocks(values, catalog).flatMap(({ path, value, block }) =>
    block.params
      .filter((param) => param.type !== "symbols")
      .map((param) => ({
        path: `${path}.${param.name}`,
        title: `${PLACES[path.split(".")[0] as string]}「${block.title}」：${param.title}`,
        param,
        text: value.params[param.name] ?? "",
      })),
  );
  return [...blocks, { path: POSITIONS, title: "部位：最多同時持有", param: POSITIONS_PARAM, text: values.maxPositions }];
}

const clean = (value: number): number => Number(value.toFixed(10));
const NICE = [1, 2, 5];

/** 加入一個參數時的預設範圍：目前值的一半到兩倍，大約 6 格。 */
export function suggest({ path, param, text }: Candidate): AxisValues {
  if (param.type === "choice") return { path, from: "", to: "", step: "" };
  const scale = isPercent(param) ? 100 : 1;
  const [low, high] = [(param.min ?? 0) * scale, (param.max ?? Number.MAX_SAFE_INTEGER) * scale];
  const whole = param.type === "int";
  const now = Number(text) || Number(toText(param, param.default)) || 1;
  const unit = whole ? 1 : clean((param.step ?? 0.01) * scale);
  const rough = Math.max(unit, (now * 1.5) / 5);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(unit, clean((NICE.findLast((n) => n * power <= rough) ?? 1) * power));
  const from = Math.max(low, clean(Math.max(1, Math.round(now / 2 / step)) * step));
  return { path, from: String(from), to: String(Math.min(high, clean(from + 5 * step))), step: String(step) };
}

/** 範圍 → 契約的候選值。 */
export function expand(axis: AxisValues, param: BlockParam): { values: Scalar[] } | { error: string } {
  if (param.type === "choice") return { values: (param.choices ?? []).map((c) => c.value) };
  const [from, to, step] = [axis.from, axis.to, axis.step].map((text) => (text.trim() === "" ? Number.NaN : Number(text))) as [number, number, number];
  if (![from, to, step].every(Number.isFinite)) return { error: "起點、終點、間距都要填數字" };
  if (step <= 0) return { error: "間距須大於 0" };
  if (from > to) return { error: "起點不得大於終點" };
  const count = Math.floor(clean((to - from) / step)) + 1;
  if (count > MAX_VALUES) return { error: `最多 ${MAX_VALUES} 個值，目前 ${count.toLocaleString("en-US")} 個` };
  const scale = isPercent(param) ? 100 : 1;
  const values = Array.from({ length: count }, (_, i) => clean((from + i * step) / scale));
  if (param.type === "int" && !values.every(Number.isInteger)) return { error: "需為整數" };
  const [low, high] = [param.min, param.max];
  if ((low !== null && (values[0] as number) < low) || (high !== null && (values.at(-1) as number) > high)) {
    return { error: `須在 ${toText(param, low)}～${toText(param, high)}${unitOf(param)} 之間` };
  }
  return { values };
}

/** 策略改了之後，已經不存在的參數就不再搜尋。 */
export const liveAxes = (search: SearchValues, options: readonly Candidate[]): { axis: AxisValues; option: Candidate }[] =>
  search.axes.flatMap((axis) => {
    const option = options.find((o) => o.path === axis.path);
    return option ? [{ axis, option }] : [];
  });

/** 組合數；有任何一個範圍填錯時為 null。 */
export function combinations(search: SearchValues, options: readonly Candidate[]): number | null {
  let total = 1;
  for (const { axis, option } of liveAxes(search, options)) {
    const found = expand(axis, option.param);
    if ("error" in found) return null;
    total *= found.values.length;
  }
  return total;
}

/** 錯誤的鍵：策略欄位同回測表單；參數為 `axis.<path>`；其餘為 `search.<欄位>` 或 `form`。 */
export function validateSearch(values: FormValues, search: SearchValues, catalog: StrategyCatalog): { spec: OptimizeSpec | null; errors: Errors } {
  const { spec: base, errors } = validate(values, catalog);
  const options = candidates(values, catalog);
  const space: OptimizeSpec["space"][number][] = [];
  for (const { axis, option } of liveAxes(search, options)) {
    const found = expand(axis, option.param);
    if ("error" in found) errors[`axis.${axis.path}`] = found.error;
    else space.push({ path: axis.path, values: found.values } as OptimizeSpec["space"][number]);
  }
  const whole = (key: keyof SearchValues, low: number, high: number): number => {
    const value = String(search[key]).trim() === "" ? Number.NaN : Number(search[key]);
    if (!Number.isInteger(value) || value < low || value > high) errors[`search.${key}`] = `需為 ${low.toLocaleString("en-US")}～${high.toLocaleString("en-US")} 的整數`;
    return value;
  };
  const maxTrials = whole("maxTrials", 2, 5000);
  const seed = whole("seed", 0, 2_147_483_647);
  const minTrades = whole("minTrades", 0, 100_000);
  const holdout = whole("holdoutYears", 0, 10);
  const train = whole("trainYears", 1, 15);
  const test = whole("testYears", 1, 5);
  const drawdown = search.maxDrawdown.trim() === "" ? null : Number(search.maxDrawdown) / 100;
  if (drawdown !== null && !(drawdown > 0 && drawdown <= 1)) errors["search.maxDrawdown"] = "須大於 0、不超過 100；不限就留空";

  const total = combinations(search, options);
  if (search.axes.length === 0 || total === 1) errors.form = "至少要搜尋一個參數，而且要有 2 組以上的組合";
  else if (total !== null && search.method === "grid" && total > maxTrials) {
    errors.form = `共有 ${total.toLocaleString("en-US")} 組，超過上限 ${maxTrials.toLocaleString("en-US")} 組；請縮小範圍、加大間距，或改用隨機搜尋`;
  }
  if (Object.keys(errors).length > 0 || !base) return { spec: null, errors };
  return {
    spec: {
      schema_version: 1,
      base,
      space: space as OptimizeSpec["space"],
      method: search.method,
      max_trials: maxTrials,
      seed,
      objective: search.objective,
      constraints: { min_trades: minTrades, max_drawdown: drawdown },
      validation: { holdout_years: holdout, walk_forward: search.walkForward, train_years: train, test_years: test },
    },
    errors,
  };
}

/** 422 → 欄位錯誤：`space.<i>` 對回第 i 個參數，其餘與回測表單共用。 */
export function searchErrors(detail: readonly unknown[], spec: OptimizeSpec, values: FormValues, catalog: StrategyCatalog): Errors {
  const rest: unknown[] = [];
  const errors: Errors = {};
  for (const item of detail) {
    const { loc = [], msg } = item as { loc?: unknown[]; msg?: string };
    const axis = loc[1] === "space" && typeof loc[2] === "number" ? spec.space[loc[2]] : undefined;
    if (axis) errors[`axis.${axis.path}`] ??= String(msg);
    else rest.push(item);
  }
  return { ...errorsFromServer(rest, values, catalog, "base"), ...errors };
}

/** 歷史紀錄 → 搜尋設定。候選值不是等距時（直接呼叫 API 送出的）取頭尾與最小間距。 */
export function searchFromSpec(spec: OptimizeSpec, options: readonly Candidate[]): SearchValues {
  const start = initialSearch();
  const axes = spec.space.flatMap(({ path, values }): AxisValues[] => {
    const option = options.find((o) => o.path === path);
    if (!option) return [];
    if (option.param.type === "choice") return [{ path, from: "", to: "", step: "" }];
    const shown = values.map((v) => Number(toText(option.param, v)));
    const gaps = shown.slice(1).map((v, i) => clean(v - (shown[i] as number)));
    return [{ path, from: String(shown[0]), to: String(shown.at(-1)), step: String(gaps.length > 0 ? Math.min(...gaps) : 1) }];
  });
  const { constraints, validation } = spec;
  return {
    axes,
    method: spec.method ?? start.method,
    maxTrials: String(spec.max_trials ?? start.maxTrials),
    seed: String(spec.seed ?? start.seed),
    objective: spec.objective ?? start.objective,
    minTrades: String(constraints?.min_trades ?? start.minTrades),
    maxDrawdown: constraints?.max_drawdown ? String(clean(constraints.max_drawdown * 100)) : "",
    holdoutYears: String(validation?.holdout_years ?? start.holdoutYears),
    walkForward: validation?.walk_forward ?? start.walkForward,
    trainYears: String(validation?.train_years ?? start.trainYears),
    testYears: String(validation?.test_years ?? start.testYears),
  };
}

/** 把一組參數填進策略，拿去跑一般回測。 */
export function applyParams(base: StrategySpecV2, params: Readonly<Record<string, Scalar>>): StrategySpecV2 {
  const spec = structuredClone(base) as unknown as Record<string, unknown>;
  for (const [path, value] of Object.entries(params)) {
    const steps = path.split(".");
    const name = steps.pop() as string;
    const place = steps.reduce<unknown>((at, key) => (at as Record<string, unknown>)[key], spec) as Record<string, unknown>;
    const target = path.startsWith("portfolio.") ? place : ((place.params ??= {}) as Record<string, unknown>);
    target[name] = value;
  }
  return spec as unknown as StrategySpecV2;
}
