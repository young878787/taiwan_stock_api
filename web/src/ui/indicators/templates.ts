/** 指標樣版：內建四組與自訂（跟著帳號）。套用＝取代目前的指標，籌碼副圖與比較不動。 */
import { catalog, defaultParams, validateParams } from "../../indicators/catalog";
import { readPreference, writePreference } from "../account/current";
import { MAX_INDICATORS } from "../state/layout_edit";
import type { Item, LayoutEdit } from "./edit";

export interface Template {
  name: string;
  indicators: Item[];
}

export const MAX_TEMPLATES = 20;
export const MAX_NAME = 20;

const item = (id: string, params: Item["params"] = {}): Item => ({ id, params: { ...defaultParams(id), ...params } });
const averages = (id: "sma" | "ema", ...days: number[]) => days.map((n) => item(id, { n }));

/** 都帶均量：成交量柱附在它上面，少了它套用後量柱會不見。 */
export const BUILTIN_TEMPLATES: readonly Template[] = [
  { name: "均線組", indicators: [...averages("sma", 5, 10, 20, 60, 120, 240), item("vol_ma")] },
  { name: "台股常用", indicators: [...averages("sma", 5, 20, 60), item("vol_ma"), item("kd"), item("macd")] },
  { name: "趨勢", indicators: [...averages("ema", 20, 60), item("boll"), item("vol_ma"), item("dmi")] },
  { name: "動能", indicators: [...averages("sma", 20), item("vol_ma"), item("rsi"), item("bias"), item("wr")] },
];

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const DASHES: readonly unknown[] = ["solid", "dashed", "dotted"];

/** 只留認得的欄位；指標不存在或參數不合法時回傳 null。 */
function readItem(raw: unknown): Item | null {
  if (!isRecord(raw) || typeof raw.id !== "string" || !isRecord(raw.params)) return null;
  const { id, params } = raw;
  const spec = catalog.indicators.find((s) => s.id === id);
  if (!spec) return null;
  const read: Item = { id, params: {} };
  try {
    read.params = validateParams(id, params);
  } catch {
    return null;
  }
  if (raw.visible === false) read.visible = false;
  for (const { name } of spec.outputs) {
    const color = isRecord(raw.style) ? raw.style[name] : undefined;
    if (typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color)) read.style = { ...read.style, [name]: color };
    const line = isRecord(raw.line) ? raw.line[name] : undefined;
    if (!isRecord(line)) continue;
    const width = Number.isInteger(line.width) && (line.width as number) >= 1 && (line.width as number) <= 4 ? { width: line.width as number } : {};
    const dash = DASHES.includes(line.dash) ? { dash: line.dash as "solid" } : {};
    read.line = { ...read.line, [name]: { ...width, ...dash } };
  }
  return read;
}

export function parseTemplates(raw: unknown): Template[] {
  if (!Array.isArray(raw)) return [];
  const seen = new Set<string>();
  return raw
    .flatMap((entry: unknown) => {
      if (!isRecord(entry) || typeof entry.name !== "string" || !Array.isArray(entry.indicators)) return [];
      const indicators = entry.indicators.map(readItem).filter((read) => read !== null);
      if (indicators.length === 0 || seen.has(entry.name) || nameProblem(entry.name) !== null) return [];
      seen.add(entry.name);
      return [{ name: entry.name, indicators: indicators.slice(0, MAX_INDICATORS) }];
    })
    .slice(0, MAX_TEMPLATES);
}

export const readTemplates = (): Template[] => parseTemplates(readPreference("indicator_templates"));

/** 名稱不能用的原因；可以用時為 null。同名的自訂樣版由畫面詢問要不要覆蓋。 */
export function nameProblem(name: string): string | null {
  const length = [...name].length;
  if (length < 1 || length > MAX_NAME) return `名稱要 1～${MAX_NAME} 個字`;
  return BUILTIN_TEMPLATES.some((template) => template.name === name) ? "這是內建樣版的名稱，請換一個" : null;
}

/** 同名取代、否則加在最後；已滿時不變。副圖位置與高度是這個版面的事，不存進樣版。 */
export function withTemplate(list: readonly Template[], { name, indicators }: Template): Template[] {
  const saved = {
    name,
    indicators: indicators.map((original) => {
      const copy = { ...original };
      delete copy.pane;
      return copy;
    }),
  };
  if (list.some((other) => other.name === name)) return list.map((other) => (other.name === name ? saved : other));
  return list.length >= MAX_TEMPLATES ? [...list] : [...list, saved];
}

/** 先重讀再寫：別的分頁可能剛改過。回傳新的清單。 */
const store = (edit: (list: Template[]) => Template[]): Template[] => {
  writePreference("indicator_templates", edit(readTemplates()));
  return readTemplates();
};
export const saveTemplate = (template: Template): Template[] => store((list) => withTemplate(list, template));
export const deleteTemplate = (name: string): Template[] => store((list) => list.filter((other) => other.name !== name));

export const applyIndicators =
  (indicators: Item[]): LayoutEdit =>
  (layout) => ({ ...layout, indicators });
