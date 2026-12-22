/** 浮動列的位置：拖動把手或用方向鍵移動，限制在圖表區內；圖表區變小時自動拉回來。 */
import type { TargetedKeyboardEvent, TargetedPointerEvent } from "preact";
import { useLayoutEffect, useRef, useState } from "preact/hooks";

import type { Spot } from "./prefs";

export interface Size {
  width: number;
  height: number;
}

const MARGIN = 8;
const KEY_STEP = 16;
const ARROWS: Record<string, readonly [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

export const clampSpot = ({ x, y }: Spot, room: Size, own: Size): Spot => ({
  x: Math.round(Math.max(MARGIN, Math.min(x, room.width - own.width - MARGIN))),
  y: Math.round(Math.max(MARGIN, Math.min(y, room.height - own.height - MARGIN))),
});

/** saved 沒有值時放在 initial 算出的位置。 */
export function useFloating(saved: Spot | undefined, initial: (room: Size, own: Size) => Spot, onMoved: (spot: Spot) => void) {
  const ref = useRef<HTMLDivElement>(null);
  const [spot, setSpot] = useState<Spot | null>(null);
  const grab = useRef<{ dx: number; dy: number } | null>(null);
  const latest = useRef({ saved, initial });
  latest.current = { saved, initial };

  const sizes = (): [Size, Size] | null => {
    const own = ref.current;
    const room = own?.offsetParent;
    return own && room ? [{ width: room.clientWidth, height: room.clientHeight }, { width: own.offsetWidth, height: own.offsetHeight }] : null;
  };
  const place = () => {
    const measured = sizes();
    if (!measured || grab.current) return;
    const { saved: wanted, initial: fallback } = latest.current;
    const next = clampSpot(wanted ?? fallback(...measured), ...measured);
    setSpot((now) => (now?.x === next.x && now.y === next.y ? now : next));
  };

  useLayoutEffect(place);
  useLayoutEffect(() => {
    const own = ref.current;
    const room = own?.offsetParent;
    if (!own || !room) return;
    const observer = new ResizeObserver(place);
    observer.observe(room);
    observer.observe(own);
    return () => observer.disconnect();
  }, []);

  const moveTo = (next: Spot): Spot => {
    const measured = sizes();
    const clamped = measured ? clampSpot(next, ...measured) : next;
    setSpot(clamped);
    return clamped;
  };

  return {
    ref,
    style: spot ? { left: `${spot.x}px`, top: `${spot.y}px` } : { visibility: "hidden" as const },
    /** 加在把手上。 */
    grip: {
      onPointerDown(event: TargetedPointerEvent<HTMLElement>) {
        if (event.button !== 0 || !spot) return;
        // 標題列上的按鈕照常點
        if (event.target !== event.currentTarget && (event.target as Element).closest("button, input")) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        grab.current = { dx: event.clientX - spot.x, dy: event.clientY - spot.y };
      },
      onPointerMove(event: TargetedPointerEvent<HTMLElement>) {
        const from = grab.current;
        if (from) moveTo({ x: event.clientX - from.dx, y: event.clientY - from.dy });
      },
      onPointerUp(event: TargetedPointerEvent<HTMLElement>) {
        const from = grab.current;
        if (!from) return;
        grab.current = null;
        onMoved(moveTo({ x: event.clientX - from.dx, y: event.clientY - from.dy }));
      },
      onPointerCancel() {
        grab.current = null;
      },
      onKeyDown(event: TargetedKeyboardEvent<HTMLElement>) {
        const step = ARROWS[event.key];
        if (!step || !spot || event.target !== event.currentTarget) return;
        event.preventDefault();
        onMoved(moveTo({ x: spot.x + step[0] * KEY_STEP, y: spot.y + step[1] * KEY_STEP }));
      },
    },
  };
}
