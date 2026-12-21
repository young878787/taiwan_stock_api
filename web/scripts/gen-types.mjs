/**
 * 由 contracts/ 的 JSON Schema 產生 TypeScript 型別。
 *
 * 用法：node scripts/gen-types.mjs           寫入 src/data/types/
 *       node scripts/gen-types.mjs --check   只比對，產生物與提交版不同即 exit 1
 *
 * 契約的 $ref 使用 https://kstock.local/contracts/... 絕對 id（或相對於它的路徑），這裡依 $id
 * 在本機解析並改寫成單一 bundle 的內部指標；jsts 的 http／file 解析器關閉，任何漏網的外部
 * 參照會直接失敗，全程不連網。
 */
import { readFileSync, readdirSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "json-schema-to-typescript";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const CONTRACTS = join(WEB, "..", "contracts");
const OUT_DIR = join(WEB, "src", "data", "types");
/** 產生檔依領域分組（單檔受 800 行上限）；新增契約檔時要在這裡指定分組。 */
const GROUPS = {
  market: ["api/common", "api/bars_json", "api/chips_json", "api/error", "api/symbol_list", "api/symbol_meta",
    "api/indicator_compute_request", "api/indicator_compute_response", "indicators"],
  user: ["api/layout", "api/layout_list", "api/watchlist", "api/watchlist_list", "drawing"],
  system: ["api/alerts", "api/job_runs", "api/logs", "api/system_status", "log_event"],
  research: ["api/backtest_job", "api/backtest_result", "api/strategies", "api/research_reports", "api/research_report", "strategy_spec"],
};

/** 預設型別名＝檔名轉 PascalCase；這裡只列例外。 */
const ROOT_NAMES = {
  "api/alerts": "AlertsResponse",
  "api/bars_json": "BarsResponse",
  "api/chips_json": "ChipsResponse",
  "api/error": "ErrorBody",
  "api/job_runs": "JobRunsResponse",
  "api/layout_list": "LayoutListResponse",
  "api/logs": "LogsResponse",
  "api/research_report": "ResearchReport",
  "api/research_reports": "ResearchReportsResponse",
  "api/strategies": "StrategiesResponse",
  "api/symbol_list": "SymbolListResponse",
  "api/watchlist_list": "WatchlistListResponse",
  drawing: "DrawingSet",
  indicators: "IndicatorCatalog",
};
const DEF_NAMES = {
  "api/common": { symbol: "StockSymbol", date: "IsoDate", nullable_date: "NullableIsoDate", datetime_tpe: "TaipeiDateTime", category: "InstrumentCategory" },
  drawing: { point: "DrawingPoint", style: "DrawingStyle", item: "DrawingItem" },
  strategy_spec: { ema_cross: "EmaCrossParams", macd_cross: "MacdCrossParams", rsi_band: "RsiBandParams", breakout: "BreakoutParams" },
};
/** 只有定義、本身不描述任何回應的 Schema。 */
const DEFS_ONLY = new Set(["api/common"]);
/** 值是「名稱 → 子 Schema」對照表的關鍵字（其鍵名不可當成關鍵字處理）。 */
const SCHEMA_MAPS = new Set(["properties", "patternProperties"]);
/** 值是純資料、不含子 Schema 的關鍵字。 */
const DATA_KEYS = new Set(["enum", "const", "default", "required", "examples"]);
const DROPPED = new Set(["$schema", "$id", "$comment", "$defs", "title", "if", "then", "else"]);

const pascal = (s) => s.split(/[_\-/]/).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join("");

function loadSchemas() {
  const files = [
    ...readdirSync(join(CONTRACTS, "api")).filter((f) => f.endsWith(".schema.json")).map((f) => `api/${f}`),
    "drawing.schema.json",
    "strategy_spec.schema.json",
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
      out[key] = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, normalize(v, ctx)]));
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
  return outputs;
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
