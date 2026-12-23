/** 導覽快捷鍵的判定：修飾鍵要完全相符，輸入中與組字中不作用。 */
import { describe, expect, it } from "vitest";

import type { Layout } from "../../../src/data";
import { navAction, nextScale } from "../../../src/ui/nav/keys";
import { keyAction, type KeyInput } from "../../../src/ui/state/keyboard";

const press = (key: string, changes: Partial<KeyInput> = {}): KeyInput => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  isComposing: false,
  target: null,
  ...changes,
});
const alt = (code: string, changes: Partial<KeyInput> = {}) => press("®", { altKey: true, code, ...changes });

describe("navAction", () => {
  it.each([
    ["ArrowLeft", "older"],
    ["ArrowRight", "newer"],
    ["Home", "earliest"],
    ["End", "latest"],
  ])("%s → %s", (key, action) => expect(navAction(press(key))).toBe(action));

  it.each([
    ["ArrowLeft", "older-half"],
    ["ArrowRight", "newer-half"],
    ["ArrowUp", "zoom-in"],
    ["ArrowDown", "zoom-out"],
  ])("Ctrl 或 ⌘＋%s → %s", (key, action) => {
    expect(navAction(press(key, { ctrlKey: true }))).toBe(action);
    expect(navAction(press(key, { metaKey: true }))).toBe(action);
  });

  it.each([
    ["KeyR", "reset"],
    ["KeyG", "goto"],
    ["KeyI", "invert"],
    ["KeyL", "log"],
    ["KeyP", "percent"],
  ])("Alt＋%s → %s（看實體按鍵，Mac 的字元不同也成立）", (code, action) => expect(navAction(alt(code))).toBe(action));

  it("上下鍵留給切換標的，Alt+Shift+R 留給矩形工具", () => {
    expect(navAction(press("ArrowUp"))).toBeNull();
    const rectangle = alt("KeyR", { shiftKey: true });
    expect(navAction(rectangle)).toBeNull();
    expect(keyAction(rectangle)).toBe("tool:rectangle");
    expect(navAction(alt("KeyR", { ctrlKey: true }))).toBeNull();
  });
  it("沒有和既有的 Alt 快捷鍵撞鍵", () => {
    for (const code of ["KeyR", "KeyG", "KeyI", "KeyL", "KeyP"]) expect(keyAction(alt(code))).toBeNull();
  });
  it("輸入框與組字中不作用", () => {
    expect(navAction(press("ArrowLeft", { target: { tagName: "INPUT" } }))).toBeNull();
    expect(navAction(press("End", { isComposing: true }))).toBeNull();
    expect(navAction(alt("KeyG", { target: { isContentEditable: true } }))).toBeNull();
  });
  it("焦點在自己會用方向鍵的元件上時讓給它，Alt 組合仍可用", () => {
    expect(navAction(press("ArrowLeft"), true)).toBeNull();
    expect(navAction(alt("KeyR"), true)).toBe("reset");
  });
});

describe("nextScale", () => {
  const layout = (changes: Partial<Layout>) => changes as Layout;
  it("再按一次回到線性", () => {
    expect(nextScale(layout({}), "log")).toBe("log");
    expect(nextScale(layout({ price_scale: "log" }), "log")).toBe("linear");
    expect(nextScale(layout({ price_scale: "log" }), "percent")).toBe("percent");
  });
  it("比較時固定為百分比", () => {
    const comparing = layout({ price_scale: "percent", compare: [{ symbol: "2317", color: "#4c6ef5" }] });
    expect(nextScale(comparing, "log")).toBe("percent");
    expect(nextScale(comparing, "percent")).toBe("percent");
  });
});
