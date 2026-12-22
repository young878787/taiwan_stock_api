/**
 * 淨值曲線（SVG，不引入圖表套件）：淨（主）、毛、同標的買進持有、基準，起點 1.0；沒有資料的序列不畫。
 * 指標移動或鍵盤左右鍵顯示該日數值；下方可展開逐月資料表。
 */
import { useEffect, useRef, useState } from "preact/hooks";

import type { BacktestResult } from "../data";
import { linePath, monthEnds, niceTicks } from "./equity";
import { HELD_LABEL } from "./format";

const HEIGHT = 260;
const MARGIN = { top: 8, right: 8, bottom: 22, left: 44 };

const SERIES = [
  { key: "net", label: "淨（含成本）" },
  { key: "gross", label: "毛（免成本）" },
  { key: "buy_and_hold", label: HELD_LABEL },
  { key: "benchmark", label: "TAIEX 報酬指數" },
] as const;

const value = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toFixed(3));

export function EquityChart({ equity }: { equity: BacktestResult["equity"] }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() => element.clientWidth > 0 && setWidth(element.clientWidth));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // 基準從缺時整欄是 null；舊版結果沒有買進持有欄
  const values = (key: (typeof SERIES)[number]["key"]): readonly (number | null)[] => equity[key] ?? [];
  const series = SERIES.filter((s) => values(s.key).some((v) => v !== null));
  const all = series.flatMap((s) => values(s.key)).filter((v): v is number => v !== null);
  const ticks = niceTicks(Math.min(...all), Math.max(...all), 4);
  const low = ticks[0] as number;
  const high = ticks[ticks.length - 1] as number;
  const last = equity.date.length - 1;
  const inner = width - MARGIN.left - MARGIN.right;
  const x = (i: number) => MARGIN.left + (last > 0 ? (inner * i) / last : 0);
  const y = (v: number) => MARGIN.top + ((HEIGHT - MARGIN.top - MARGIN.bottom) * (high - v)) / (high - low);

  const move = (index: number) => setHover(Math.min(last, Math.max(0, index)));
  const onPointer = (event: PointerEvent) => {
    const left = (event.currentTarget as SVGElement).getBoundingClientRect().left;
    move(Math.round(((event.clientX - left - MARGIN.left) / inner) * last));
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    move((hover ?? last) + (event.key === "ArrowLeft" ? -1 : 1));
  };

  return (
    <figure class="bt-equity">
      <figcaption class="bt-legend">
        <span>淨值（起點 1.0）</span>
        {series.map((s) => (
          <span key={s.key} class="bt-legend-item">
            <span class={`bt-key bt-key-${s.key}`} aria-hidden="true" />
            {s.label}
          </span>
        ))}
      </figcaption>
      <div class="bt-plot" ref={box}>
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label="淨值曲線；左右鍵逐日查看"
          tabIndex={0}
          onPointerMove={onPointer}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKey}
          onBlur={() => setHover(null)}
        >
          {ticks.map((tick) => (
            <g key={tick}>
              <line class={tick === 1 ? "bt-baseline" : "bt-grid"} x1={MARGIN.left} x2={width - MARGIN.right} y1={y(tick)} y2={y(tick)} />
              <text class="bt-tick" x={MARGIN.left - 6} y={y(tick)} text-anchor="end" dominant-baseline="middle">
                {tick.toFixed(2)}
              </text>
            </g>
          ))}
          {[...new Set([0, Math.round(last / 2), last])].map((i) => (
            <text key={i} class="bt-tick" x={x(i)} y={HEIGHT - 6} text-anchor={i === 0 ? "start" : i === last ? "end" : "middle"}>
              {equity.date[i]}
            </text>
          ))}
          {[...series].reverse().map((s) => (
            <path key={s.key} class={`bt-line bt-line-${s.key}`} d={linePath(values(s.key), x, y)} />
          ))}
          {hover !== null && <line class="bt-crosshair" x1={x(hover)} x2={x(hover)} y1={MARGIN.top} y2={HEIGHT - MARGIN.bottom} />}
        </svg>
        {hover !== null && (
          // 靠右半邊時佔位排在右側；放不下時佔位縮短，提示框不超出圖面（窄螢幕）
          <div class={x(hover) > width / 2 ? "bt-tooltip-row bt-tooltip-end" : "bt-tooltip-row"}>
            <span style={{ flexBasis: `${(x(hover) > width / 2 ? width - x(hover) : x(hover)) + 8}px` }} />
            <div class="bt-tooltip" role="status">
              <div>{equity.date[hover]}</div>
              {series.map((s) => (
                <div key={s.key}>
                  <span class={`bt-key bt-key-${s.key}`} aria-hidden="true" />
                  {s.label} <b>{value(values(s.key)[hover])}</b>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
      <details onToggle={(e) => setTable(e.currentTarget.open)}>
        <summary>資料表（每月最後交易日的淨值）</summary>
        {table && (
          <div class="bt-scroll bt-scroll-tall">
            <table class="bt-table">
              <thead>
                <tr>
                  <th>日期</th>
                  {series.map((s) => (
                    <th key={s.key}>{s.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {monthEnds(equity.date).map((i) => (
                  <tr key={i}>
                    <td>{equity.date[i]}</td>
                    {series.map((s) => (
                      <td key={s.key}>{value(values(s.key)[i])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </figure>
  );
}
