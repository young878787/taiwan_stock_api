import { describe, expect, it, vi } from "vitest";

import { commandKey } from "../../../src/ui/command/keys";
import type { KeyInput } from "../../../src/ui/state/keyboard";

function press(key: string, patch: Partial<KeyInput> = {}) {
  const services = { dialog: { value: null }, exporter: { saveImage: vi.fn() } };
  const openIndicators = vi.fn();
  const input: KeyInput = { key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: { tagName: "BODY" }, ...patch };
  const result = commandKey(input, services as never, openIndicators);
  return { result, dialog: services.dialog.value, saved: services.exporter.saveImage.mock.calls.length, indicators: openIndicators.mock.calls.length };
}
/** 焦點在 selector 裡面的元素上。 */
const inside = (selector: string): KeyInput["target"] => ({ tagName: "BUTTON", closest: (list: string) => (list.includes(selector) ? {} : null) }) as KeyInput["target"];

describe("指令面板的快捷鍵", () => {
  it("英數字與輸入法第一鍵：開面板，字元照常落入", () => {
    for (const key of ["2", "0", "a", "Z", "Process"]) expect(press(key)).toMatchObject({ result: "type", dialog: { kind: "palette", mode: "all" } });
    for (const key of ["Enter", "Tab", "F5", "台", " ", "ArrowUp", "?"]) expect(press(key)).toMatchObject({ result: null, dialog: null });
  });

  it("Ctrl/⌘+K、逗號、斜線、Alt+S", () => {
    expect(press("k", { ctrlKey: true })).toMatchObject({ result: "handled", dialog: { kind: "palette", mode: "all" } });
    expect(press("K", { metaKey: true })).toMatchObject({ result: "handled" });
    expect(press(",")).toMatchObject({ result: "handled", dialog: { kind: "palette", mode: "interval" } });
    expect(press("/")).toMatchObject({ result: "handled", dialog: null, indicators: 1 });
    expect(press("ß", { code: "KeyS", altKey: true })).toMatchObject({ result: "handled", saved: 1 });
  });

  it("帶修飾鍵的字母留給別的快捷鍵與瀏覽器", () => {
    expect(press("z", { ctrlKey: true }).result).toBeNull();
    expect(press("k", { ctrlKey: true, shiftKey: true }).result).toBeNull();
    expect(press("A", { shiftKey: true }).result).toBeNull();
    expect(press("t", { code: "KeyT", altKey: true }).result).toBeNull();
  });

  it("輸入框、組字中、對話框與選單裡不觸發；一般按鈕上可以直接打字", () => {
    for (const tagName of ["INPUT", "TEXTAREA", "SELECT"]) expect(press("2", { target: { tagName } }).result).toBeNull();
    expect(press("k", { ctrlKey: true, target: { tagName: "INPUT" } }).result).toBeNull();
    expect(press("2", { isComposing: true }).result).toBeNull();
    for (const selector of ["[role=dialog]", "[role=menu]", ".popover-content"]) expect(press("2", { target: inside(selector) }).result).toBeNull();
    expect(press("2", { target: inside("（無）") }).result).toBe("type");
  });
});
