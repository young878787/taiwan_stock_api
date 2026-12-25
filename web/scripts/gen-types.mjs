/**
 * 由 contracts/ 的 JSON Schema 產生 TypeScript 型別。
 *
 * 用法：node scripts/gen-types.mjs           寫入 src/data/types/
 *       node scripts/gen-types.mjs --check   只比對，產生物與提交版不同即 exit 1
 *
 * 契約的 $ref 使用 https://kstock.local/contracts/... 絕對 id（或相對於它的路徑），這裡依 $id
 * 在本機解析並改寫成單一 bundle 的內部指標；jsts 的 http／file 解析器關閉，任何漏網的外部
 * 參照會直接失敗，全程不連網。
 *
 * 另由 contracts/openapi.v2.json（API 實作產生）輸出 openapi.ts，並產生 openapi-compat.ts 讓 tsc
 * 確認兩邊型別可互相指派。前端一律用 Schema 產生的型別：openapi.ts 只有匿名欄位型別，沒有
 * StockSymbol、IsoDate 這些別名。
 */
import { readFileSync, readdirSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "json-schema-to-typescript";
import openapiTS, { astToString } from "openapi-typescript";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const CONTRACTS = join(WEB, "..", "contracts");
const OUT_DIR = join(WEB, "src", "data", "types");
/** 產生檔依領域分組（單檔受 800 行上限）；新增契約檔時要在這裡指定分組。 */
const GROUPS = {
  market: ["api/common", "api/bars_json", "api/bars_intraday", "api/live_quotes", "api/live_focus_request", "api/chips_json", "api/error", "api/query_bars", "api/query_chips", "api/quotes", "api/symbol_list", "api/symbol_meta",
    "api/indicator_compute_request", "api/indicator_compute_response", "indicators"],
  account: ["api/auth_user", "api/login_request", "api/password_request", "api/preference", "api/preference_request"],
  user: ["api/drawing_event", "api/drawing_ops_request", "api/drawing_ops_response", "api/layout", "api/layout_list", "api/watchlist", "api/watchlist_list", "drawing"],
  system: ["api/alerts", "api/job_runs", "api/logs", "api/system_status", "log_event"],
  research: ["api/backtest_job_v1", "api/backtest_result_v1", "api/strategies_v1", "api/research_reports", "api/research_report", "strategy_spec_v1", "api/market_cap"],
  backtest: ["api/backtest_job", "api/backtest_list", "api/backtest_result", "api/backtest_trades", "api/backtest_update", "strategy_spec"],
  strategy: ["api/optimize_result", "api/strategies", "optimize_spec", "strategy_blocks"],
};

/** 預設型別名＝檔名轉 PascalCase；這裡只列例外。 */
const ROOT_NAMES = {
  "api/alerts": "AlertsResponse",
  "api/bars_intraday": "IntradayBarsResponse",
  "api/bars_json": "BarsResponse",
  "api/chips_json": "ChipsResponse",
  "api/error": "ErrorBody",
  "api/job_runs": "JobRunsResponse",
  "api/layout_list": "LayoutListResponse",
  "api/live_quotes": "LiveQuotesResponse",
  "api/logs": "LogsResponse",
  "api/market_cap": "MarketCapResponse",
  "api/query_bars": "QueryBarsResponse",
  "api/query_chips": "QueryChipsResponse",
  "api/quotes": "QuotesResponse",
  "api/research_report": "ResearchReport",
  "api/research_reports": "ResearchReportsResponse",
  "api/strategies_v1": "StrategiesResponse",
  "api/backtest_job_v1": "BacktestJob",
  "api/backtest_result_v1": "BacktestResult",
  strategy_spec_v1: "StrategySpec",
  "api/strategies": "StrategyCatalogResponse",
  "api/backtest_job": "BacktestJobV2",
  "api/backtest_result": "BacktestResultV2",
  strategy_spec: "StrategySpecV2",
  strategy_blocks: "StrategyCatalog",
  "api/symbol_list": "SymbolListResponse",
  "api/watchlist_list": "WatchlistListResponse",
  drawing: "DrawingSet",
  indicators: "IndicatorCatalog",
};
const DEF_NAMES = {
  "api/common": { symbol: "StockSymbol", date: "IsoDate", nullable_date: "NullableIsoDate", datetime_tpe: "TaipeiDateTime", bar_time: "BarTime", category: "InstrumentCategory" },
  drawing: { point: "DrawingPoint", style: "DrawingStyle", item: "DrawingItem" },
  "api/drawing_ops_request": { op: "DrawingOp" },
  "api/drawing_ops_response": { result: "DrawingOpResult" },
  strategy_spec: { block: "BlockCall" },
  strategy_blocks: { available: "FieldAvailability", param: "BlockParam", block: "StrategyBlock" },
  optimize_spec: { axis: "SearchAxis" },
  strategy_spec_v1: { ema_cross: "EmaCrossParams", macd_cross: "MacdCrossParams", rsi_band: "RsiBandParams", breakout: "BreakoutParams" },
};
/** 只有定義、本身不描述任何回應的 Schema。 */
const DEFS_ONLY = new Set(["api/common"]);
/** 值是「名稱 → 子 Schema」對照表的關鍵字（其鍵名不可當成關鍵字處理）。 */
const SCHEMA_MAPS = new Set(["properties", "patternProperties"]);
/** 值是純資料、不含子 Schema 的關鍵字。 */
const DATA_KEYS = new Set(["enum", "const", "default", "required", "examples"]);
const DROPPED = new Set(["$schema", "$id", "$comment", "$defs", "title", "if", "then", "else"]);

/** Schema 型別名 → 對應的 OpenAPI 元件（省略＝同名）。 */
const OPENAPI_SOURCES = {
  Indicator: "IndicatorDefinition",
  Param: "IndicatorParam",
  ChipsResponse: ["InstitutionalChips", "MarginChips"],
  QueryChipsResponse: ["QueryInstitutional", "QueryMargin"],
};
/** 與 Schema 型別比對的項目（左欄為 Schema 型別名）。 */
const OPENAPI_COMPARED = [
  "AlertsResponse", "AuthUser", "BacktestJobV2", "BacktestList", "BacktestResultV2", "BacktestTrades", "BacktestUpdate", "BarsResponse", "BlockCall", "BlockParam", "ChipsResponse", "DrawingItem",
  "DrawingOp", "DrawingOpResult", "DrawingOpsRequest", "DrawingOpsResponse", "DrawingPoint", "DrawingSet", "DrawingStyle",
  "ErrorBody", "Indicator", "IndicatorCatalog", "IndicatorComputeRequest", "IndicatorComputeResponse", "IntradayBarsResponse",
  "JobRunsResponse", "Layout", "LayoutListResponse", "LiveFocusRequest", "LiveQuotesResponse", "LogEvent", "LoginRequest", "LogsResponse", "MarketCapResponse", "OptimizeResult", "OptimizeSpec", "Param",
  "PasswordRequest", "Preference", "PreferenceRequest", "QueryBarsResponse", "QueryChipsResponse", "QuotesResponse", "ResearchReport",
  "ResearchReportsResponse", "SearchAxis", "StrategyBlock", "StrategyCatalog", "StrategySpecV2", "SymbolListResponse", "SymbolMeta", "SystemStatus",
  "Watchlist", "WatchlistListResponse",
];
/** 只有定義、OpenAPI 沒有對應元件；drawing_event 是 SSE 的 data，OpenAPI 只描述成字串。v1 是舊紀錄的格式，API 不再使用。 */
const OPENAPI_MISSING = new Set([
  "api/common", "api/drawing_event",
  "api/strategies", // 內容就是 strategy_blocks 的別名
  "api/backtest_job_v1", "api/backtest_result_v1", "api/strategies_v1", "strategy_spec_v1",
]);

const pascal = (s) => s.split(/[_\-/]/).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join("");

function loadSchemas() {
  const files = [
    ...readdirSync(join(CONTRACTS, "api")).filter((f) => f.endsWith(".schema.json")).map((f) => `api/${f}`),
    "drawing.schema.json",
    "strategy_spec.schema.json",
    "strategy_spec_v1.schema.json",
    "optimize_spec.schema.json",
    "strategy_blocks.schema.json",
    "log_event.schema.json", // logs.schema.json 引用
    "indicators.schema.json", // GET /api/v2/indicators 回傳指標目錄本身
  ].sort();
  return files.map((file) => {
    const schema = JSON.parse(readFileSync(join(CONTRACTS, file), "utf-8"));
    const key = file.replace(/\.schema\.json$/, "");
    return { key, schema, id: schema.$id ?? `https://kstock.local/contracts/${file}` };
  });
}

/** (檔案 id, JSON pointer) → bundle 內的型別名。 */
function nameTable(schemas) {
  const table = new Map();
  const used = new Set();
  const add = (ref, name, group) => {
    if (used.has(name)) throw new Error(`型別名稱重複：${name}（${ref}）`);
    used.add(name);
    table.set(ref, { name, group });
  };
  for (const { key, schema, id } of schemas) {
    const group = Object.keys(GROUPS).find((g) => GROUPS[g].includes(key));
    if (!group) throw new Error(`契約 ${key} 尚未指定分組（scripts/gen-types.mjs 的 GROUPS）`);
    if (!DEFS_ONLY.has(key)) add(id, ROOT_NAMES[key] ?? pascal(key.split("/").pop()), group);
    for (const def of Object.keys(schema.$defs ?? {})) add(`${id}#/$defs/${def}`, DEF_NAMES[key]?.[def] ?? pascal(def), group);
  }
  return table;
}

/** 沒有任何限制的屬性是「任意 JSON」；產生器預設會寫成物件，比契約窄。 */
function anything(schema) {
  return Object.keys(schema).every((key) => key === "description") ? { ...schema, tsType: "unknown" } : null;
}

/** 移除不影響型別的關鍵字、改寫 $ref；ctx 記錄目前檔案、分組與需要跨檔 import 的型別。 */
function normalize(node, ctx) {
  if (Array.isArray(node)) return node.map((n) => normalize(n, ctx));
  if (node === null || typeof node !== "object") return node;
  if (typeof node.$ref === "string") {
    const url = new URL(node.$ref, ctx.baseId).href.replace(/#$/, "");
    const target = ctx.names.get(url);
    if (!target) throw new Error(`無法解析 $ref：${node.$ref}（於 ${ctx.baseId}）`);
    // $ref 旁的 default 等註記會讓產生器複製出 Foo1、Foo2，一律只留參照本身
    if (target.group === ctx.group) return { $ref: `#/$defs/${target.name}` };
    ctx.imports.set(target.name, target.group);
    return { tsType: target.name };
  }
  const out = {};
  for (const [key, value] of Object.entries(node)) {
    if (DROPPED.has(key)) continue;
    if (SCHEMA_MAPS.has(key)) {
      out[key] = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, anything(v) ?? normalize(v, ctx)]));
    } else if (DATA_KEYS.has(key)) {
      out[key] = value;
    } else if (key === "allOf") {
      // 條件式移除後只剩註解的分支不影響型別，留著會產生多餘的 {[k: string]: unknown} & …
      const branches = normalize(value, ctx).filter((b) => Object.keys(b).some((k) => k !== "description"));
      if (branches.length > 0) out[key] = branches;
    } else {
      out[key] = normalize(value, ctx);
    }
  }
  return out;
}

/**
 * 「if 判別欄 const → then 覆寫屬性」且涵蓋判別欄全部列舉值時，轉成可辨識聯集
 * （chips 的 kind、StrategySpec 的 template）；其餘條件式對型別沒有意義，之後丟掉。
 */
function toUnion(schema) {
  const branches = (schema.allOf ?? []).map((b) => ({
    cond: Object.entries(b.if?.properties ?? {}),
    then: b.then?.properties,
  }));
  if (branches.length === 0 || branches.some((b) => b.cond.length !== 1 || !b.then || !("const" in b.cond[0][1]))) {
    return schema;
  }
  const tag = branches[0].cond[0][0];
  const values = schema.properties?.[tag]?.enum;
  const covered = new Set(branches.map((b) => b.cond[0][1].const));
  if (!values || !values.every((v) => covered.has(v))) return schema;
  const variants = branches.map((b) => ({
    type: "object",
    additionalProperties: schema.additionalProperties,
    required: schema.required,
    properties: { ...schema.properties, ...b.then, [tag]: { const: b.cond[0][1].const } },
  }));
  return { $id: schema.$id, title: schema.title, description: schema.description, $defs: schema.$defs, oneOf: variants };
}

async function generate() {
  const schemas = loadSchemas();
  const names = nameTable(schemas);
  const outputs = {};
  for (const group of Object.keys(GROUPS)) {
    const defs = {};
    const imports = new Map();
    for (const { key, schema, id } of schemas.filter((s) => GROUPS[group].includes(s.key))) {
      const ctx = { baseId: id, group, names, imports };
      const put = (name, node, description) => {
        defs[name] = { ...normalize(node, ctx), title: name, ...(description ? { description } : {}) };
      };
      if (!DEFS_ONLY.has(key)) {
        put(names.get(id).name, toUnion(schema), [schema.title, schema.description].filter(Boolean).join("\n"));
      }
      for (const [def, node] of Object.entries(schema.$defs ?? {})) {
        put(names.get(`${id}#/$defs/${def}`).name, node, node.description ?? node.title);
      }
    }
    outputs[`${group}.ts`] = await compileGroup(defs, imports);
  }
  Object.assign(outputs, await generateOpenapi(schemas, names));
  return outputs;
}

/** 移除說明文字與 format 註記：型別比對用不到，留著會讓產生檔超過單檔行數上限。 */
function stripDocs(node) {
  if (Array.isArray(node)) return node.map(stripDocs);
  if (node === null || typeof node !== "object") return node;
  const entries = Object.entries(node).filter(([k, v]) => !(["description", "title", "format"].includes(k) && typeof v === "string"));
  return Object.fromEntries(entries.map(([k, v]) => [k, stripDocs(v)]));
}

/** `roots` 與它們引用到的元件的型別。只產元件：paths 展開後超過單檔行數上限，且本體型別都是元件。 */
async function openapiTypes(doc, roots) {
  const all = doc.components.schemas;
  const picked = new Set(roots);
  for (const name of picked) {
    for (const [, ref] of JSON.stringify(all[name]).matchAll(/#\/components\/schemas\/(\w+)/g)) picked.add(ref);
  }
  const schemas = Object.fromEntries(Object.entries(all).filter(([name]) => picked.has(name)));
  const ast = await openapiTS(
    { openapi: doc.openapi, info: doc.info, paths: {}, components: { schemas: stripDocs(schemas) } },
    { defaultNonNullable: false },
  );
  return astToString(ast).replace(/^ *\/\*\* @enum \{\w+\} \*\/\n/gm, ""); // 只重述型別的註解，佔行數
}

async function generateOpenapi(schemas, names) {
  const doc = JSON.parse(readFileSync(join(CONTRACTS, "openapi.v2.json"), "utf-8"));
  const components = doc.components.schemas;
  for (const { key, id } of schemas.filter((s) => !OPENAPI_MISSING.has(s.key))) {
    const name = names.get(id).name;
    if (!OPENAPI_COMPARED.includes(name)) throw new Error(`契約 ${key} 尚未列入 OPENAPI_COMPARED`);
  }
  const groupOf = new Map([...names.values()].map(({ name, group }) => [name, group]));
  // 全部元件放一檔會超過單檔行數上限：回測與最佳化的另放一檔
  const fileOf = (name) => (["backtest", "strategy"].includes(groupOf.get(name)) ? "Backtest" : "Api");
  const roots = { Api: [], Backtest: [] };
  const imports = [];
  const checks = [];
  const covered = new Set();
  for (const name of OPENAPI_COMPARED) {
    const group = groupOf.get(name);
    const sources = [OPENAPI_SOURCES[name] ?? name].flat();
    for (const source of sources) {
      if (!(source in components)) throw new Error(`openapi.v2.json 缺元件 ${source}`);
      covered.add(source);
      roots[fileOf(name)].push(source);
    }
    imports.push([group, name]);
    checks.push(`  Assert<Same<${name}, ${sources.map((source) => `${fileOf(name)}["${source}"]`).join(" | ")}>>,\n`);
  }
  const bodies = JSON.stringify(Object.values(doc.paths)).matchAll(/#\/components\/schemas\/(\w+)/g);
  const unchecked = [...new Set([...bodies].map((m) => m[1]))].filter((name) => !covered.has(name));
  if (unchecked.length > 0) throw new Error(`端點本體型別未比對：${unchecked.join(", ")}`);

  const banner = "// 由 web/scripts/gen-types.mjs 從 contracts/openapi.v2.json 產生，勿手改；重產：pnpm -C web gen:types\n";
  const byGroup = Map.groupBy(imports, ([group]) => group);
  const importLines = [...byGroup.keys()].sort().map((group) => {
    const list = byGroup.get(group).map(([, name]) => name).join(",\n  ");
    return `import type {\n  ${list},\n} from "./${group}";\n`;
  });
  const compat = `${banner}// tsc 型別檢查即測試：任一行不成立，代表 API 實作與手寫 Schema 的型別分歧。
${importLines.join("")}import type { components as ApiComponents } from "./openapi";
import type { components as BacktestComponents } from "./openapi-backtest";

type Api = ApiComponents["schemas"];
type Backtest = BacktestComponents["schemas"];
/** 連同所有巢狀欄位改為必填：抓出「一邊少了選填欄位」這種單靠可指派性看不出的差異。 */
type Deep<T> = T extends object ? { [K in keyof T]-?: Deep<T[K]> } : T;
type Mutual<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;
type Same<A, B> = Mutual<A, B> extends true ? Mutual<Deep<A>, Deep<B>> : false;
type Assert<T extends true> = T;

export type OpenapiCompat = [
${checks.join("")}];
`;
  return {
    "openapi.ts": banner + (await openapiTypes(doc, roots.Api)),
    "openapi-backtest.ts": banner + (await openapiTypes(doc, roots.Backtest)),
    "openapi-compat.ts": compat,
  };
}

async function compileGroup(defs, imports) {
  const sorted = Object.fromEntries(Object.entries(defs).sort(([a], [b]) => (a < b ? -1 : 1)));
  const bundle = { title: "ContractsBundle", type: "object", additionalProperties: false, properties: {}, $defs: sorted };
  const code = await compile(bundle, "ContractsBundle", {
    bannerComment: "",
    unreachableDefinitions: true,
    ignoreMinAndMaxItems: true,
    unknownAny: true,
    $refOptions: { resolve: { http: false, file: false } },
    style: { printWidth: 140 },
  });
  const byGroup = Map.groupBy([...imports].sort(([a], [b]) => (a < b ? -1 : 1)), ([, group]) => group);
  const importLines = [...byGroup.keys()].sort().map((group) => {
    const list = byGroup.get(group).map(([name]) => name).join(", ");
    return `import type { ${list} } from "./${group}";\n`;
  });
  const body = code
    .replace(/export interface ContractsBundle \{\}\n/, "")
    // 產生器附在每個型別上的「referenced by ContractsBundle」樣板註解沒有資訊量
    .replace(/\n \*\n \* This interface was referenced by[^\n]*\n \* via the `definition` "\w+"\./g, "")
    .replace(/\/\*\*\n \* This interface was referenced by[^\n]*\n \* via the `definition` "\w+"\.\n \*\/\n/g, "");
  const banner = "// 由 web/scripts/gen-types.mjs 從 contracts/ 的 JSON Schema 產生，勿手改；重產：pnpm -C web gen:types\n";
  return `${banner}${importLines.join("")}\n${body.trim()}\n`;
}

const outputs = await generate();
const check = process.argv.includes("--check");
const stale = [];
const existing = existsSync(OUT_DIR) ? readdirSync(OUT_DIR) : [];
for (const [file, code] of Object.entries(outputs)) {
  const path = join(OUT_DIR, file);
  if (!check) {
    mkdirSync(OUT_DIR, { recursive: true });
    writeFileSync(path, code);
  } else if (!existsSync(path) || readFileSync(path, "utf-8").replaceAll("\r\n", "\n") !== code) {
    stale.push(file);
  }
}
stale.push(...existing.filter((f) => !(f in outputs)));
if (stale.length > 0) {
  process.stderr.write(`型別與 contracts/ 不一致：${stale.join(", ")}；執行 pnpm -C web gen:types\n`);
  process.exit(1);
}
