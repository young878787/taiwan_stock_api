import { describe, expect, it } from "vitest";

import { keyAction, type KeyInput } from "../../../src/ui/state/keyboard";

const press = (key: string, patch: Partial<KeyInput> = {}): KeyInput => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  isComposing: false,
  target: { tagName: "BODY" },
  ...patch,
});

describe("鍵盤快捷鍵", () => {
  it("Esc、Delete；/ 與 Ctrl+K 歸指令面板（command/keys.ts）", () => {
    expect(keyAction(press("/"))).toBeNull();
    expect(keyAction(press("k", { ctrlKey: true }))).toBeNull();
    expect(keyAction(press("Escape"))).toBe("escape");
    expect(keyAction(press("Delete"))).toBe("delete");
  });

  it("Ctrl/⌘+Z 復原、Ctrl+Shift+Z 與 Ctrl+Y 重做；輸入框中交給瀏覽器", () => {
    expect(keyAction(press("z", { ctrlKey: true }))).toBe("undo");
    expect(keyAction(press("Z", { metaKey: true, shiftKey: true }))).toBe("redo");
    expect(keyAction(press("y", { ctrlKey: true }))).toBe("redo");
    expect(keyAction(press("z"))).toBeNull();
    expect(keyAction(press("z", { ctrlKey: true, target: { tagName: "INPUT" } }))).toBeNull();
  });

  it("輸入框、下拉選單與可編輯區中一律不觸發", () => {
    for (const target of [{ tagName: "INPUT" }, { tagName: "TEXTAREA" }, { tagName: "SELECT" }, { tagName: "DIV", isContentEditable: true }]) {
      for (const key of ["?", "Delete", "Escape"]) expect(keyAction(press(key, { target }))).toBeNull();
    }
  });

  it("組字中與帶修飾鍵不觸發", () => {
    expect(keyAction(press("?", { isComposing: true }))).toBeNull();
    for (const modifier of ["ctrlKey", "metaKey", "altKey"] as const) expect(keyAction(press("?", { [modifier]: true }))).toBeNull();
    expect(keyAction(press("a"))).toBeNull();
  });

  it("Alt＋字母選繪圖工具：看實體按鍵，Mac 的 ⌥T 會變成 †", () => {
    const alt = (code: string, patch: Partial<KeyInput> = {}) => keyAction(press("†", { code, altKey: true, ...patch }));
    expect(["KeyT", "KeyH", "KeyJ", "KeyV", "KeyC", "KeyF"].map((code) => alt(code))).toEqual(
      ["trend_line", "horizontal_line", "horizontal_ray", "vertical_line", "cross_line", "fib_retracement"].map((tool) => `tool:${tool}`),
    );
    expect(alt("KeyR", { shiftKey: true })).toBe("tool:rectangle");
    expect(alt("KeyR")).toBeNull();
    expect(alt("KeyT", { shiftKey: true })).toBeNull();
    expect(alt("KeyT", { target: { tagName: "INPUT" } })).toBeNull();
    expect(alt("KeyT", { isComposing: true })).toBeNull();
  });

  it("Ctrl/⌘ 組合：複製、貼上、全部隱藏；其他交給瀏覽器", () => {
    expect(keyAction(press("c", { ctrlKey: true }))).toBe("copy");
    expect(keyAction(press("v", { metaKey: true }))).toBe("paste");
    expect(keyAction(press("˙", { code: "KeyH", metaKey: true, altKey: true }))).toBe("hide-all");
    expect(keyAction(press("C", { ctrlKey: true, shiftKey: true }))).toBeNull();
    expect(keyAction(press("t", { code: "KeyT", ctrlKey: true, altKey: true }))).toBeNull();
    expect(keyAction(press("v", { ctrlKey: true, target: { tagName: "TEXTAREA" } }))).toBeNull();
  });

  it("? 開說明；Mac 的 delete 鍵是 Backspace", () => {
    expect(keyAction(press("?", { shiftKey: true }))).toBe("help");
    expect(keyAction(press("Backspace"))).toBe("delete");
  });
});
