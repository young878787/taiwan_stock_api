/** SVG 圖共用：跟著容器變寬、以指標或左右鍵逐點查看、不超出圖面的提示框。 */
import type { ComponentChildren } from "preact";
import { useLayoutEffect, useRef, useState } from "preact/hooks";

export const MARGIN = { top: 10, right: 10, bottom: 22, left: 64 };

export function useWidth(initial = 720) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);
  // 畫面出現前先量一次，窄螢幕不會先閃過預設寬度
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const measure = () => element.clientWidth > 0 && setWidth(element.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [box, width] as const;
}

/** 目前查看第幾點；`locate` 把圖內的 x 座標換成索引。 */
export function useCursor(count: number, locate: (x: number) => number) {
  const [index, setIndex] = useState<number | null>(null);
  const move = (next: number) => setIndex(Math.min(count - 1, Math.max(0, next)));
  return {
    index: index !== null && index < count ? index : null,
    handlers: {
      tabIndex: 0,
      onPointerMove: (event: PointerEvent) => move(locate(event.clientX - (event.currentTarget as SVGElement).getBoundingClientRect().left)),
      onPointerLeave: () => setIndex(null),
      onKeyDown: (event: KeyboardEvent) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        move((index ?? count) + (event.key === "ArrowLeft" ? -1 : index === null ? 0 : 1));
      },
      onBlur: () => setIndex(null),
    },
  };
}

/** 靠右半邊時佔位排在右側；放不下時佔位縮短，提示框不超出圖面（窄螢幕）。 */
export function Tooltip({ x, width, children }: { x: number; width: number; children: ComponentChildren }) {
  const right = x > width / 2;
  return (
    <div class={right ? "bt-tooltip-row bt-tooltip-end" : "bt-tooltip-row"}>
      <span style={{ flexBasis: `${(right ? width - x : x) + 8}px` }} />
      <div class="bt-tooltip" role="status">
        {children}
      </div>
    </div>
  );
}

interface AxisProps {
  ticks: readonly number[];
  y: (value: number) => number;
  width: number;
  format: (value: number) => string;
  /** 這條線畫得比其他格線明顯。 */
  baseline: number;
}

export function YAxis({ ticks, y, width, format, baseline }: AxisProps) {
  return (
    <>
      {ticks.map((tick) => (
        <g key={tick}>
          <line class={tick === baseline ? "bt-baseline" : "bt-grid-line"} x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} />
          <text class="bt-tick" x={MARGIN.left - 6} y={y(tick)} text-anchor="end" dominant-baseline="middle">
            {format(tick)}
          </text>
        </g>
      ))}
    </>
  );
}
