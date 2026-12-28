/** 假的分頁可見狀態（單元測試沒有 document）。 */
import { vi } from "vitest";

export function fakePage() {
  const listeners = new Set<() => void>();
  let visible = true;
  vi.stubGlobal("document", {
    get visibilityState() {
      return visible ? "visible" : "hidden";
    },
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
  });
  return {
    show(next: boolean): void {
      visible = next;
      for (const listener of [...listeners]) listener();
    },
    restore: () => vi.unstubAllGlobals(),
  };
}
