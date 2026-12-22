import { describe, expect, it } from "vitest";

import { keyAction, type KeyInput } from "../../../src/ui/state/keyboard";

const press = (key: string, patch: Partial<KeyInput> = {}): KeyInput => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  isComposing: false,
  target: { tagName: "BODY" },
  ...patch,
});

describe("鍵盤快捷鍵", () => {
  it("/ 聚焦搜尋、Esc、Delete", () => {
    expect(keyAction(press("/"))).toBe("search");
    expect(keyAction(press("Escape"))).toBe("escape");
    expect(keyAction(press("Delete"))).toBe("delete");
  });

  it("輸入框、下拉選單與可編輯區中一律不觸發", () => {
    for (const target of [{ tagName: "INPUT" }, { tagName: "TEXTAREA" }, { tagName: "SELECT" }, { tagName: "DIV", isContentEditable: true }]) {
      for (const key of ["/", "Delete", "Escape"]) expect(keyAction(press(key, { target }))).toBeNull();
    }
  });

  it("組字中與帶修飾鍵不觸發", () => {
    expect(keyAction(press("/", { isComposing: true }))).toBeNull();
    for (const modifier of ["ctrlKey", "metaKey", "altKey"] as const) expect(keyAction(press("/", { [modifier]: true }))).toBeNull();
    expect(keyAction(press("a"))).toBeNull();
  });
});
