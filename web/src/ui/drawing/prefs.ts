/**
 * 繪圖操作的個人偏好（收藏、每組上次的工具、上次樣式、浮動列位置、磁吸），跟著帳號。
 * 樣式會隨新線條送到伺服器，讀回時逐欄檢查，壞掉的欄位丟掉。
 */
import type { DrawingOptions, DrawingTool, MagnetMode } from "../../chart";
import type { DrawingStyle, Preferences } from "../../data";
import { TRAITS } from "./tools";

/** 相對圖表區左上角的像素。 */
export interface Spot {
  x: number;
  y: number;
}
export type ToolDefaults = Omit<DrawingOptions, "text">;
export type FloatingName = "favorites" | "style" | "settings";

export interface DrawingPrefs {
  favorites: readonly DrawingTool[];
  /** 收藏列被關掉。 */
  favoritesClosed: boolean;
  spots: Partial<Record<FloatingName, Spot>>;
  /** 每組上次用的工具。 */
  chosen: Readonly<Record<string, DrawingTool>>;
  magnet: MagnetMode;
  /** 磁吸關掉後再打開時用哪一種。 */
  magnetKind: Exclude<MagnetMode, "off">;
  continuous: boolean;
  /** 垃圾桶連鎖定的線條一起移除。 */
  removeLocked: boolean;
  defaults: Partial<Record<DrawingTool, ToolDefaults>>;
}

export type PrefsStore = Pick<Preferences, "read" | "write">;
const COLOR = /^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/;

type Loose = Record<string, unknown>;
const record = (value: unknown): Loose => (value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Loose) : {});
const isTool = (value: unknown): value is DrawingTool => typeof value === "string" && Object.hasOwn(TRAITS, value);
const within = (value: unknown, low: number, high: number): value is number => typeof value === "number" && value >= low && value <= high;
const isColor = (value: unknown): value is string => typeof value === "string" && COLOR.test(value);

function readStyle(value: unknown): DrawingStyle {
  const { color, width, dash, fill, font_size } = record(value);
  return {
    ...(isColor(color) && { color }),
    ...(within(width, 0.5, 40) && { width }),
    ...((dash === "solid" || dash === "dashed" || dash === "dotted") && { dash }),
    ...(isColor(fill) && { fill }),
    ...(within(font_size, 8, 72) && { font_size }),
  };
}

function readDefaults(value: unknown): ToolDefaults {
  const { style, levels, qtyLots, extendLeft, extendRight, middleLine } = record(value);
  return {
    style: readStyle(style),
    ...(Array.isArray(levels) && levels.length > 0 && levels.length <= 20 && levels.every(Number.isFinite) && { levels: levels as number[] }),
    ...(within(qtyLots, 0.001, 1e6) && { qtyLots }),
    ...(typeof extendLeft === "boolean" && { extendLeft }),
    ...(typeof extendRight === "boolean" && { extendRight }),
    ...(typeof middleLine === "boolean" && { middleLine }),
  };
}

export function loadPrefs(store: PrefsStore): DrawingPrefs {
  const raw = record(store.read("drawing_defaults"));
  const spots: DrawingPrefs["spots"] = {};
  for (const name of ["favorites", "style", "settings"] as const) {
    const { x, y } = record(record(raw.spots)[name]);
    if (Number.isFinite(x) && Number.isFinite(y)) spots[name] = { x: x as number, y: y as number };
  }
  const defaults: DrawingPrefs["defaults"] = {};
  for (const [tool, value] of Object.entries(record(raw.defaults))) if (isTool(tool)) defaults[tool] = readDefaults(value);
  return {
    favorites: Array.isArray(raw.favorites) ? [...new Set(raw.favorites.filter(isTool))] : [],
    favoritesClosed: raw.favoritesClosed === true,
    spots,
    chosen: Object.fromEntries(Object.entries(record(raw.chosen)).filter((entry): entry is [string, DrawingTool] => isTool(entry[1]))),
    magnet: raw.magnet === "weak" || raw.magnet === "strong" ? raw.magnet : "off",
    magnetKind: raw.magnetKind === "strong" ? "strong" : "weak",
    continuous: raw.continuous === true,
    removeLocked: raw.removeLocked === true,
    defaults,
  };
}

export const savePrefs = (store: PrefsStore, prefs: DrawingPrefs): void => store.write("drawing_defaults", { ...prefs });
