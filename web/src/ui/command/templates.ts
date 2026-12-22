/** 內建指標樣版。用到目錄還沒有的指標時，那一組不列出。 */
import type { Layout } from "../../data";
import { catalog, defaultParams } from "../../indicators/catalog";

type Item = Layout["indicators"][number];

export interface Template {
  name: string;
  indicators: Item[];
}

const use = (id: string, params: Record<string, number> = {}): [string, Record<string, number>] => [id, params];
const smas = (...days: number[]) => days.map((n) => use("sma", { n }));

const BUILTIN = [
  { name: "均線組", items: [...smas(5, 10, 20, 60, 120, 240), use("vol_ma")] },
  { name: "台股常用", items: [...smas(5, 20, 60), use("vol_ma"), use("kd"), use("macd")] },
  { name: "趨勢", items: [use("ema", { n: 20 }), use("ema", { n: 60 }), use("boll"), use("dmi")] },
  { name: "動能", items: [use("sma", { n: 20 }), use("rsi"), use("bias"), use("wr")] },
];

const known = new Set(catalog.indicators.map(({ id }) => id));

export const TEMPLATES: readonly Template[] = BUILTIN.filter(({ items }) => items.every(([id]) => known.has(id))).map(({ name, items }) => ({
  name,
  indicators: items.map(([id, params]) => ({ id, params: { ...defaultParams(id), ...params } })),
}));

export const MA_TEMPLATE = TEMPLATES[0] as Template;
