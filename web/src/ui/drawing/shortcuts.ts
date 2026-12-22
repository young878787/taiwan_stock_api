/** 快捷鍵的顯示文字與說明清單；判定在 state/keyboard.ts。 */
import type { DrawingTool } from "../../chart";
import { toolName } from "../format/labels";
import { TOOL_KEYS } from "../state/keyboard";

const MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
const SYMBOLS: Record<string, string> = { Ctrl: "⌘", Alt: "⌥", Shift: "⇧" };

/** 「Ctrl+Alt+H」；Mac 顯示成「⌘⌥H」。 */
export const keyText = (keys: string, mac = MAC): string =>
  mac
    ? keys
        .split("+")
        .map((key) => SYMBOLS[key] ?? key)
        .join("")
    : keys;

export function toolKey(tool: DrawingTool): string | undefined {
  const found = TOOL_KEYS.find((key) => key.tool === tool);
  return found && keyText(`Alt+${found.shift ? "Shift+" : ""}${found.code.slice(3)}`);
}

export const SHORTCUTS: readonly { name: string; keys: readonly (readonly [string, string])[] }[] = [
  { name: "繪圖工具", keys: TOOL_KEYS.map(({ tool }) => [toolKey(tool) ?? "", toolName(tool)] as const) },
  {
    name: "線條",
    keys: [
      [keyText("Ctrl+C"), "複製選取的線條"],
      [keyText("Ctrl+V"), "貼上線條"],
      ["Delete", "刪除選取的線條"],
      [keyText("Ctrl+Alt+H"), "隱藏或顯示全部線條"],
      [keyText("Ctrl+Z"), "復原"],
      [keyText("Ctrl+Shift+Z"), "重做"],
    ],
  },
  {
    name: "一般",
    keys: [
      ["/", "搜尋標的"],
      ["Esc", "取消繪圖、取消選取、關閉浮層"],
      ["?", "快捷鍵說明"],
    ],
  },
];
