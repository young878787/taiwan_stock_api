/** 重播中的快捷鍵（無 DOM 依賴）。含 Shift 的是 TradingView 的按法。 */
import { isTyping, type KeyInput } from "../state/keyboard";

export type ReplayKey = "toggle" | "forward" | "back";

/** onControl＝焦點以鍵盤停在按鈕等元件上：空白鍵留給該元件。 */
export function replayKey(event: KeyInput, onControl = false): ReplayKey | null {
  if (event.isComposing || event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) return null;
  if (event.key === "ArrowRight") return "forward";
  if (event.key === "ArrowLeft") return "back";
  if (event.key === "ArrowDown") return event.shiftKey ? "toggle" : null;
  return event.key === " " && !event.shiftKey && !onControl ? "toggle" : null;
}
