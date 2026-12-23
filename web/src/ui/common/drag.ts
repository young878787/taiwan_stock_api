/**
 * 拖動標題列移動對話框，限制在視窗內。
 * 用 left／top 而不是 transform：有 transform 時，裡面固定定位的浮層會改以對話框為基準而跑位。
 */
import type { RefObject, TargetedPointerEvent } from "preact";
import { useRef } from "preact/hooks";

const MARGIN = 8;
const within = (value: number, room: number, own: number): number => Math.max(MARGIN, Math.min(value, room - own - MARGIN));

export function useDrag(target: RefObject<HTMLElement | null>) {
  const grab = useRef<{ dx: number; dy: number } | null>(null);
  const release = () => {
    grab.current = null;
  };
  return {
    onPointerDown(event: TargetedPointerEvent<HTMLElement>) {
      const own = target.current?.getBoundingClientRect();
      if (event.button !== 0 || !own || (event.target as Element).closest("button")) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      grab.current = { dx: event.clientX - own.left, dy: event.clientY - own.top };
    },
    onPointerMove(event: TargetedPointerEvent<HTMLElement>) {
      const own = target.current;
      if (!own || !grab.current) return;
      own.style.margin = "0";
      own.style.left = `${within(event.clientX - grab.current.dx, window.innerWidth, own.offsetWidth)}px`;
      own.style.top = `${within(event.clientY - grab.current.dy, window.innerHeight, own.offsetHeight)}px`;
    },
    onPointerUp: release,
    onPointerCancel: release,
  };
}
