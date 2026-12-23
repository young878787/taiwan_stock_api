import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { catalog, validateParams } from "../../../src/indicators";
import { readFavorites, toggleFavorite } from "../../../src/ui/indicators/favorites";
import {
  applyIndicators,
  BUILTIN_TEMPLATES,
  deleteTemplate,
  MAX_TEMPLATES,
  nameProblem,
  parseTemplates,
  readTemplates,
  saveTemplate,
  withTemplate,
} from "../../../src/ui/indicators/templates";
import { newLayout } from "../../../src/ui/state/defaults";

const sma = { id: "sma", params: { n: 5, source: "close" } };
const template = (name: string) => ({ name, indicators: [sma] });

beforeEach(() => {
  const saved = new Map<string, string>();
  vi.stubGlobal("window", {
    localStorage: { getItem: (key: string) => saved.get(key) ?? null, setItem: (key: string, value: string) => void saved.set(key, value) },
  });
});
afterEach(() => vi.unstubAllGlobals());

describe("內建樣版", () => {
  const listed = (name: string) =>
    BUILTIN_TEMPLATES.find((t) => t.name === name)?.indicators.map(({ id, params }) => [id, ...Object.values(params).filter((v) => typeof v === "number")]);

  it("四組的內容", () => {
    expect(BUILTIN_TEMPLATES.map(({ name }) => name)).toEqual(["均線組", "台股常用", "趨勢", "動能"]);
    expect(listed("均線組")).toEqual([["sma", 5], ["sma", 10], ["sma", 20], ["sma", 60], ["sma", 120], ["sma", 240], ["vol_ma", 5, 20]]);
    expect(listed("台股常用")).toEqual([["sma", 5], ["sma", 20], ["sma", 60], ["vol_ma", 5, 20], ["kd", 9, 3, 3], ["macd", 12, 26, 9]]);
    expect(listed("趨勢")).toEqual([["ema", 20], ["ema", 60], ["boll", 20, 2], ["vol_ma", 5, 20], ["dmi", 14, 14]]);
    expect(listed("動能")).toEqual([["sma", 20], ["vol_ma", 5, 20], ["rsi", 14], ["bias", 20], ["wr", 14]]);
  });

  it("參數都合法", () => {
    for (const { indicators } of BUILTIN_TEMPLATES) for (const { id, params } of indicators) expect(validateParams(id, params)).toEqual(params);
  });

  it("套用＝取代指標，籌碼與比較不動", () => {
    const before = { ...newLayout(), chips: [{ kind: "margin" as const, series: "short_ratio" as const }], compare: [{ symbol: "2317", color: "#112233" }] };
    const after = applyIndicators([sma])(before);
    expect(after).toEqual({ ...before, indicators: [sma] });
  });
});

describe("自訂樣版", () => {
  it("名稱 1～20 字，不能用內建的名稱", () => {
    expect(nameProblem("")).toMatch(/1～20/);
    expect(nameProblem("字".repeat(21))).toMatch(/1～20/);
    expect(nameProblem("字".repeat(20))).toBeNull();
    expect(nameProblem("均線組")).toMatch(/內建/);
  });

  it("存、覆蓋、刪除；副圖高度不存", () => {
    expect(saveTemplate({ name: "短線", indicators: [{ ...sma, pane: { height: 120 } }] })).toEqual([template("短線")]);
    saveTemplate(template("長線"));
    const rsi = { id: "rsi", params: { n: 7, source: "close" } };
    expect(saveTemplate({ name: "短線", indicators: [rsi] })).toEqual([{ name: "短線", indicators: [rsi] }, template("長線")]);
    expect(deleteTemplate("短線")).toEqual([template("長線")]);
    expect(readTemplates()).toEqual([template("長線")]);
  });

  it("最多 20 組，滿了仍可覆蓋", () => {
    const full = Array.from({ length: MAX_TEMPLATES }, (_, i) => template(`樣版${i}`));
    expect(withTemplate(full, template("再一組"))).toEqual(full);
    expect(withTemplate(full, { name: "樣版3", indicators: [] })[3]?.indicators).toEqual([]);
  });

  it("儲存內容壞掉或過時：只留認得的部分", () => {
    expect(parseTemplates("壞掉")).toEqual([]);
    expect(
      parseTemplates([
        null,
        { name: "沒有清單" },
        { name: "都不認得", indicators: [{ id: "nope", params: {} }, { id: "sma", params: { n: 0 } }] },
        { name: "均線組", indicators: [sma] },
        {
          name: "樣式",
          indicators: [
            {
              ...sma,
              visible: false,
              style: { value: "#AABBCC", other: "#000000" },
              line: { value: { width: 9, dash: "dotted" } },
              extra: 1,
            },
          ],
        },
        template("樣式"),
      ]),
    ).toEqual([{ name: "樣式", indicators: [{ ...sma, visible: false, style: { value: "#AABBCC" }, line: { value: { dash: "dotted" } } }] }]);
  });
});

describe("收藏", () => {
  it("切換並保存，依目錄順序；不認得的代號略過", () => {
    expect(readFavorites()).toEqual([]);
    toggleFavorite("rsi");
    toggleFavorite("nope");
    expect(toggleFavorite("sma")).toEqual(["sma", "rsi"]);
    expect(toggleFavorite("rsi")).toEqual(["sma"]);
    expect(catalog.indicators.some(({ id }) => id === "sma")).toBe(true);
  });
});
