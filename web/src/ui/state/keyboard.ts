/** 全域快捷鍵的判定（無 DOM 依賴）。輸入框與組字中一律不觸發。 */
import type { DrawingTool } from "../../chart";

export interface KeyInput {
  key: string;
  /** 實體按鍵。Alt 組合一律看它：Mac 的 ⌥ 會把 key 換成特殊字元。 */
  code?: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  isComposing: boolean;
  target: { tagName?: string; isContentEditable?: boolean } | null;
}

export type KeyAction =
  | "search"
  | "escape"
  | "delete"
  | "undo"
  | "redo"
  | "copy"
  | "paste"
  | "hide-all"
  | "help"
  | `tool:${DrawingTool}`;

const ACTIONS: Record<string, KeyAction> = { "/": "search", Escape: "escape", Delete: "delete", Backspace: "delete", "?": "help" };

/** 繪圖工具的快捷鍵（都帶 Alt）。 */
export const TOOL_KEYS: readonly { tool: DrawingTool; code: string; shift?: boolean }[] = [
  { tool: "trend_line", code: "KeyT" },
  { tool: "horizontal_line", code: "KeyH" },
  { tool: "horizontal_ray", code: "KeyJ" },
  { tool: "vertical_line", code: "KeyV" },
  { tool: "cross_line", code: "KeyC" },
  { tool: "fib_retracement", code: "KeyF" },
  { tool: "rectangle", code: "KeyR", shift: true },
];

export const isTyping = (target: KeyInput["target"]): boolean =>
  target !== null && (target.isContentEditable === true || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName ?? ""));

export function keyAction(event: KeyInput): KeyAction | null {
  if (event.isComposing || isTyping(event.target)) return null;
  const command = event.ctrlKey || event.metaKey;
  if (event.altKey) {
    if (command) return event.code === "KeyH" && !event.shiftKey ? "hide-all" : null;
    const found = TOOL_KEYS.find(({ code, shift }) => code === event.code && (shift ?? false) === event.shiftKey);
    return found ? `tool:${found.tool}` : null;
  }
  if (command) {
    const key = event.key.toLowerCase();
    if (key === "z") return event.shiftKey ? "redo" : "undo";
    if (event.shiftKey) return null;
    return key === "y" ? "redo" : key === "c" ? "copy" : key === "v" ? "paste" : null;
  }
  return ACTIONS[event.key] ?? null;
}
