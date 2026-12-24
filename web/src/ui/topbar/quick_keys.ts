/**
 * 圖表頁的快速鍵：空白鍵與方向鍵切換清單裡的標的（直接打字開指令面板在 command/keys.ts）。
 * 只在 keyboard.ts 的 keyAction 沒有認領該按鍵時才問這裡；焦點在任何控制項上都不觸發。
 */
export interface QuickInput {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  isComposing: boolean;
}

export type QuickKey = "next" | "previous";

/** 這些元素（含其中的內容）自己會處理按鍵。 */
export const CONTROL = "input, textarea, select, button, a, [contenteditable], [role=dialog], [role=menu], [role=group], [role=separator]";

const BARS = ".topbar, .range-bar, .tool-rail, .side-rail, .nav-pane";
/**
 * 用滑鼠點過的工具列按鈕不留焦點：否則接著按 ↑↓、空白鍵會被按鈕吃掉，不能換標的。
 * 鍵盤操作（detail 為 0）不動；會展開浮層的按鈕也不動，它要靠焦點收 Esc。
 */
export function releaseFocus({ target, detail }: Pick<MouseEvent, "target" | "detail">): void {
  const button = detail > 0 ? (target as Element | null)?.closest?.<HTMLElement>("button, a") : null;
  if (button && button === document.activeElement && button.closest(BARS) && !button.hasAttribute("aria-haspopup")) button.blur();
}

/** onControl：事件的目標落在控制項上。 */
export function quickKey(event: QuickInput, onControl: boolean): QuickKey | null {
  if (onControl || event.isComposing || event.ctrlKey || event.metaKey || event.altKey) return null;
  if (event.key === " ") return event.shiftKey ? "previous" : "next";
  if (event.key === "ArrowDown" && !event.shiftKey) return "next";
  return event.key === "ArrowUp" && !event.shiftKey ? "previous" : null;
}
