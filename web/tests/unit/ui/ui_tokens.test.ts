import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { FONT_FAMILY, PALETTES } from "../../../src/chart/kline/theme";

const css = readFileSync(new URL("../../../src/styles/tokens.css", import.meta.url), "utf-8");

function tokens(selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  const body = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})/g)].map(([, name, value]) => [name, value]));
}

function luminance(hex: string): number {
  const channel = (at: number) => {
    const v = parseInt(hex.slice(at, at + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}
function contrast(a: string, b: string): number {
  const [low, high] = [luminance(a), luminance(b)].sort((x, y) => x - y) as [number, number];
  return (high + 0.05) / (low + 0.05);
}

describe.each([
  ["light", ":root"],
  ["dark", ':root[data-theme="dark"]'],
] as const)("%s 主題", (theme, selector) => {
  const t = tokens(selector);

  it.each([
    ["text", "bg"],
    ["text", "panel"],
    ["text", "hover"],
    ["muted", "bg"],
    ["muted", "panel"],
    ["muted", "hover"],
    ["accent-text", "bg"],
    ["accent-text", "accent-bg"],
    ["up", "bg"],
    ["down", "bg"],
    ["danger", "panel"],
    ["warn", "warn-bg"],
    ["warn", "panel"],
  ])("%s 對 %s 的對比 ≥ 4.5:1", (fg, bg) => {
    expect(contrast(t[fg] as string, t[bg] as string)).toBeGreaterThanOrEqual(4.5);
  });

  it("canvas 配色與 token 相同", () => {
    const { up, down, flat, text, background, drawing } = PALETTES[theme];
    expect({ up, down, flat, text, background, drawing }).toEqual({
      up: t.up,
      down: t.down,
      flat: t.muted,
      text: t.text,
      background: t.bg,
      drawing: t.accent,
    });
  });

  it("副圖分隔線對底色的對比 ≥ 2:1，且比格線明顯", () => {
    const { separator, grid, background } = PALETTES[theme];
    expect(contrast(separator, background)).toBeGreaterThanOrEqual(2);
    expect(contrast(separator, background)).toBeGreaterThan(contrast(grid, background));
  });
});

it("canvas 字型與頁面相同", () => {
  expect(css).toContain(`--font: ${FONT_FAMILY};`);
});
