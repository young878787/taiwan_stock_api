/** 繪圖工具的圖示（自繪，24×24、1.6 線寬；圓點＝要點的錨點）。 */
import type { ComponentChildren } from "preact";

import type { DrawingTool } from "../../chart";

const dot = (cx: number, cy: number) => <circle key={`${cx},${cy}`} cx={cx} cy={cy} r="1.9" fill="var(--icon-dot, currentColor)" stroke="none" />;
const dash = { "stroke-dasharray": "2.4 2.4" };

const SHAPES: Record<DrawingTool, ComponentChildren> = {
  trend_line: [<path d="M5 18 19 6" />, dot(5, 18), dot(19, 6)],
  ray: [<path d="M5 17 21 5" />, dot(5, 17), dot(12.5, 11.4)],
  horizontal_line: [<path d="M2.5 12h19" />, dot(12, 12)],
  horizontal_ray: [<path d="M5 12h16.5" />, dot(5, 12)],
  vertical_line: [<path d="M12 2.5v19" />, dot(12, 12)],
  cross_line: [<path d="M12 2.5v19M2.5 12h19" />, dot(12, 12)],
  arrow: [<path d="M5 18 18.5 6.5M11.5 6h7.3v7" />, dot(5, 18)],
  parallel_channel: [<path d="M4 13 17 4M7 20l13-9" />, <path d="m5.5 16.5 13-9" {...dash} />, dot(4, 13), dot(17, 4), dot(7, 20)],
  rectangle: [<rect x="4.5" y="6.5" width="15" height="11" rx="1" />, dot(4.5, 6.5), dot(19.5, 17.5)],
  ellipse: [<ellipse cx="12" cy="12" rx="8.5" ry="5.5" />, dot(12, 6.5), dot(20.5, 12)],
  triangle: [<path d="M12 5 20 18.5H4z" />, dot(12, 5), dot(20, 18.5), dot(4, 18.5)],
  polyline: [<path d="m3.5 17 5-8 5.5 5 6.5-9" />, dot(3.5, 17), dot(8.5, 9), dot(14, 14), dot(20.5, 5)],
  brush: <path d="M4 19c4 1 5-1 4.5-3.5S10 12 12 13s3.5-1 4-4 2-4.5 4-5" />,
  highlighter: [<path d="M4 15c4-6 6 4 9-2s4-4 7-3" stroke-width="6" stroke-opacity="0.35" />, <path d="M4 15c4-6 6 4 9-2s4-4 7-3" />],
  fib_retracement: [<path d="M3 5h18M3 19h18" />, <path d="M3 10h18M3 14h18" {...dash} />, dot(6, 19), dot(18, 5)],
  fib_extension: [<path d="m4 19 5-8 4 5" />, <path d="M12 8h9M12 4.5h9M13 12h8" {...dash} />, dot(4, 19), dot(9, 11), dot(13, 16)],
  fib_channel: [<path d="M3 11 15 3M9 21l12-8" />, <path d="M5 14.5 17 6.5M7 18l12-8" {...dash} />, dot(3, 11), dot(15, 3)],
  long_position: [<rect x="4" y="4.5" width="16" height="8.5" rx="1" />, <path d="M4 13v5.5h16V13" {...dash} />, <path d="M12 11V6.8M9.8 8.8 12 6.6l2.2 2.2" />],
  short_position: [<rect x="4" y="11" width="16" height="8.5" rx="1" />, <path d="M4 11V5.5h16V11" {...dash} />, <path d="M12 13v4.2M9.8 15.2l2.2 2.2 2.2-2.2" />],
  text: <path d="M5 7V5h14v2M12 5v14M9.5 19h5" />,
  callout: [<path d="M5 4.5h14a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1h-7l-5 5v-5H5a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1z" />, <path d="M8 8.2h8M8 11h5" />],
  price_label: [<path d="M3.5 12 8 7h12a.8.8 0 0 1 .8.8v8.4a.8.8 0 0 1-.8.8H8z" />, <path d="M11 12h6" />],
  measure: [<path d="M12 3v18M3 12h18" {...dash} />, <path d="M12 5.5 9.8 8M12 5.5 14.2 8M18.5 12 16 9.8M18.5 12 16 14.2" />],
  limit_price: [<path d="M3 5h18M3 19h18" />, <path d="M12 16V8M9.5 10.3 12 7.8l2.5 2.5M9.5 13.7l2.5 2.5 2.5-2.5" />],
};

export function ToolIcon({ tool, size = 20 }: { tool: DrawingTool; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="1.6"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      {SHAPES[tool]}
    </svg>
  );
}
