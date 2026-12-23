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
  {
    name: "標的與指令",
    keys: [
      ["0～9、A～Z", "直接打字換標的"],
      [keyText("Ctrl+K"), "指令面板"],
      [",", "切換週期"],
      ["/", "新增指標"],
      ["↑、↓", "清單的上一檔、下一檔"],
      ["空白鍵", "清單的下一檔；重播中為播放、暫停"],
    ],
  },
  {
    name: "圖表",
    keys: [
      ["←、→", "移動一根；重播中為後退、前進"],
      [keyText("Ctrl+←、→"), "移動半個畫面"],
      [keyText("Ctrl+↑、↓"), "放大、縮小"],
      ["Home、End", "最早、最新一根"],
      [keyText("Shift+滾輪"), "左右平移"],
      [keyText("Ctrl+滾輪"), "以游標為中心縮放"],
      ["雙擊空白處", "最大化或還原副圖"],
      [keyText("Ctrl+雙擊"), "收合或展開副圖"],
      [keyText("Alt+G"), "跳到日期"],
      [keyText("Alt+R"), "重設圖表"],
      [keyText("Alt+I"), "反轉座標"],
      [keyText("Alt+L"), "對數座標"],
      [keyText("Alt+P"), "百分比座標"],
      [keyText("Alt+S"), "下載圖片"],
    ],
  },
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
      ["Esc", "取消繪圖、取消選取、關閉浮層"],
      ["?", "快捷鍵說明"],
    ],
  },
];
