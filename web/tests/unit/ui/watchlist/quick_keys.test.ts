import { describe, expect, it } from "vitest";

import { quickKey, type QuickInput } from "../../../../src/ui/topbar/quick_keys";
import { withRecent } from "../../../../src/ui/topbar/recents";
import { keyAction } from "../../../../src/ui/state/keyboard";

const press = (key: string, extra: Partial<QuickInput> = {}): QuickInput => ({
  key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, ...extra,
});

describe("圖表頁快速鍵", () => {
  it("英數字與符號歸指令面板（command/keys.ts），這裡不處理", () => {
    for (const key of ["2", "a", "Process", "/", ",", "Enter", "Tab", "F5", "台", "Shift"]) expect(quickKey(press(key), false)).toBeNull();
  });

  it("空白鍵與方向鍵切換標的", () => {
    expect(quickKey(press(" "), false)).toBe("next");
    expect(quickKey(press(" ", { shiftKey: true }), false)).toBe("previous");
    expect(quickKey(press("ArrowDown"), false)).toBe("next");
    expect(quickKey(press("ArrowUp"), false)).toBe("previous");
  });

  it("焦點在控制項、組字中、帶修飾鍵都不觸發", () => {
    expect(quickKey(press("ArrowDown"), true)).toBeNull();
    expect(quickKey(press(" "), true)).toBeNull();
    expect(quickKey(press(" ", { isComposing: true }), false)).toBeNull();
    for (const mod of ["ctrlKey", "metaKey", "altKey"] as const) expect(quickKey(press("ArrowDown", { [mod]: true }), false)).toBeNull();
  });

  it("不與 keyboard.ts 已認領的按鍵重疊", () => {
    for (const key of ["?", "Escape", "Delete"]) {
      expect(keyAction({ ...press(key), target: null })).not.toBeNull();
      expect(quickKey(press(key), false)).toBeNull();
    }
  });
});

it("最近看過：最新在前、不重複、有上限", () => {
  expect(withRecent(["2317", "2330"], "2330")).toEqual(["2330", "2317"]);
  expect(withRecent(Array.from({ length: 9 }, (_, i) => String(i)), "x")).toHaveLength(9);
});
