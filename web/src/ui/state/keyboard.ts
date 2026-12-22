/** 全域快捷鍵的判定（無 DOM 依賴）。輸入框中一律不觸發。 */
export interface KeyInput {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  isComposing: boolean;
  target: { tagName?: string; isContentEditable?: boolean } | null;
}

export type KeyAction = "search" | "escape" | "delete";

const ACTIONS: Record<string, KeyAction> = { "/": "search", Escape: "escape", Delete: "delete" };

export const isTyping = (target: KeyInput["target"]): boolean =>
  target !== null && (target.isContentEditable === true || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName ?? ""));

export function keyAction(event: KeyInput): KeyAction | null {
  if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) return null;
  return ACTIONS[event.key] ?? null;
}
