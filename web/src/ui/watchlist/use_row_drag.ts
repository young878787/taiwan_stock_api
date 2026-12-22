/** 拖曳換序：滑鼠拖整列、觸控拖把手；捲動區上下緣自動捲動，Esc 取消。落點計算在 arrange.ts。 */
import type { RefObject } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { dropAt, type Box } from "./arrange";
import type { Place } from "./edit";

/** 移動超過這個距離才算拖曳，否則是點選。 */
const THRESHOLD = 5;
const EDGE = 36;
const SCROLL_STEP = 10;

export interface Drag {
  symbol: string;
  /** 插入線在捲動內容裡的高度。 */
  line: number;
}

/** scroller 裡的 [data-drop] 依序是分組標題（data-drop 空字串）與各列（data-drop＝代碼），data-section 為所屬分組。 */
function measure(scroller: HTMLElement): Box[] {
  return [...scroller.querySelectorAll<HTMLElement>("[data-drop]")].map((node) => {
    const { top, bottom } = node.getBoundingClientRect();
    return { section: node.dataset.section || null, symbol: node.dataset.drop || null, top, bottom };
  });
}

export function useRowDrag(scroller: RefObject<HTMLElement | null>, enabled: boolean, onDrop: (symbol: string, place: Place) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const stop = useRef<() => void>(() => {});
  useEffect(() => () => stop.current(), []);

  const start = (event: PointerEvent, symbol: string) => {
    const root = scroller.current;
    const grip = (event.target as HTMLElement).closest(".row-grip") !== null;
    if (!root || !enabled || event.button !== 0 || (event.pointerType !== "mouse" && !grip)) return;
    const from = event.clientY;
    let y = from;
    let place: Place | null = null;
    let frame = 0;

    const tick = () => {
      const view = root.getBoundingClientRect();
      const push = y < view.top + EDGE ? -1 : y > view.bottom - EDGE ? 1 : 0;
      root.scrollTop += push * SCROLL_STEP;
      const target = dropAt(measure(root), Math.min(view.bottom - 1, Math.max(view.top, y)));
      place = target && { section: target.section, before: target.before };
      if (target) setDrag({ symbol, line: target.line - view.top + root.scrollTop });
      frame = requestAnimationFrame(tick);
    };
    const move = (e: PointerEvent) => {
      if (e.pointerId !== event.pointerId) return;
      y = e.clientY;
      if (frame === 0 && Math.abs(y - from) > THRESHOLD) frame = requestAnimationFrame(tick);
    };
    const finish = (commit: boolean) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      window.removeEventListener("keydown", key, true);
      stop.current = () => {};
      if (frame === 0) return;
      cancelAnimationFrame(frame);
      setDrag(null);
      // 放開時瀏覽器還會送一個 click，不能當成切換標的
      const swallow = (e: Event) => e.stopPropagation();
      window.addEventListener("click", swallow, { capture: true, once: true });
      setTimeout(() => window.removeEventListener("click", swallow, true));
      if (commit && place) onDrop(symbol, place);
    };
    const up = (e: PointerEvent) => e.pointerId === event.pointerId && finish(true);
    const cancel = (e: PointerEvent) => e.pointerId === event.pointerId && finish(false);
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      finish(false);
    };
    stop.current();
    stop.current = () => finish(false);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
    window.addEventListener("keydown", key, true);
  };

  return { drag, start };
}
