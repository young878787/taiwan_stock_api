/**
 * 權益與回撤（SVG，不引入圖表套件），上下兩格共用同一條時間軸；沒有資料的序列不畫。
 * 指標移動或鍵盤左右鍵顯示該日數值；下方可展開逐月資料表。
 */
import { useMemo, useState } from "preact/hooks";

import type { BacktestResultV2 } from "../../data";
import { BENCHMARK_LABEL, EMPTY, HELD_LABEL, percent, shortTwd, twd } from "../format";
import { areaPath, linePath, monthEnds, niceTicks, yearStarts } from "./axis";
import { MARGIN, Tooltip, useCursor, useWidth, YAxis } from "./plot";

const EQUITY = { top: MARGIN.top, height: 220 };
/** 兩格之間留給回撤標題。 */
const DRAWDOWN = { top: EQUITY.top + EQUITY.height + 34, height: 90 };
const HEIGHT = DRAWDOWN.top + DRAWDOWN.height + MARGIN.bottom;

const SERIES = [
  { key: "equity", label: "策略" },
  { key: "benchmark", label: BENCHMARK_LABEL },
  { key: "buy_and_hold", label: HELD_LABEL },
] as const;

type Curve = BacktestResultV2["curve"];

interface Props {
  curve: Curve;
  /** 起點；畫成比較明顯的格線。 */
  capital: number;
  title?: string;
  /** 座標軸與提示框的數字格式；預設為金額。 */
  axisFormat?: (value: number) => string;
  valueFormat?: (value: number | null | undefined) => string;
}

export function EquityChart({ curve, capital, title = "權益（元）", axisFormat = shortTwd, valueFormat = twd }: Props) {
  const [box, width] = useWidth();
  const [table, setTable] = useState(false);
  const last = curve.date.length - 1;
  const inner = Math.max(1, width - MARGIN.left - MARGIN.right);
  const x = (i: number) => MARGIN.left + (last > 0 ? (inner * i) / last : 0);
  const { index, handlers } = useCursor(curve.date.length, (at) => Math.round(((at - MARGIN.left) / inner) * last));

  // 滑鼠移動只改十字線；曲線的路徑不重算
  const plot = useMemo(() => {
    const series = SERIES.flatMap(({ key, label }) => {
      const values: readonly (number | null)[] | null = curve[key];
      return values?.some((v) => v !== null) ? [{ key, label, values }] : [];
    });
    let [low, high] = [capital, capital];
    for (const { values } of series) {
      for (const v of values) {
        if (v === null) continue;
        if (v < low) low = v;
        if (v > high) high = v;
      }
    }
    const ticks = niceTicks(low, high, 4);
    const depth = niceTicks(curve.drawdown.reduce((a, b) => Math.min(a, b), -0.02), 0, 2);
    const scale = (range: readonly number[], pane: { top: number; height: number }) => {
      const [from, to] = [range[0] as number, range.at(-1) as number];
      return (v: number) => pane.top + (pane.height * (to - v)) / (to - from);
    };
    const [y, yDepth] = [scale(ticks, EQUITY), scale(depth, DRAWDOWN)];
    return {
      series,
      ticks,
      depth,
      y,
      yDepth,
      lines: series.map((s) => ({ key: s.key, d: linePath(s.values, x, y) })),
      drawdown: linePath(curve.drawdown, x, yDepth),
      wash: areaPath(curve.drawdown, x, yDepth, 0),
      years: yearStarts(curve.date, inner),
    };
  }, [curve, capital, width]);

  return (
    <figure class="bt-figure">
      <figcaption class="bt-legend">
        <b>{title}</b>
        {plot.series.map((s) => (
          <span key={s.key}>
            <span class={`bt-key bt-key-${s.key}`} aria-hidden="true" />
            {s.label}
          </span>
        ))}
      </figcaption>
      <div class="bt-plot" ref={box}>
        <svg width={width} height={HEIGHT} role="img" aria-label="權益曲線與回撤；左右鍵逐日查看" {...handlers}>
          <YAxis ticks={plot.ticks} y={plot.y} width={width} format={axisFormat} baseline={capital} />
          <text class="bt-pane-title" x={MARGIN.left} y={DRAWDOWN.top - 10}>
            策略回撤（距前高）
          </text>
          <YAxis ticks={plot.depth} y={plot.yDepth} width={width} format={(v) => percent(v, false, 0)} baseline={0} />
          {plot.years.map(({ index: i, label, anchor }) => (
            <text key={i} class="bt-tick" x={x(i)} y={HEIGHT - 6} text-anchor={anchor}>
              {label}
            </text>
          ))}
          <path class="bt-wash" d={plot.wash} />
          <path class="bt-line bt-line-equity bt-line-drawdown" d={plot.drawdown} />
          {[...plot.lines].reverse().map((line) => (
            <path key={line.key} class={`bt-line bt-curve bt-line-${line.key}`} d={line.d} />
          ))}
          {index !== null && <line class="bt-crosshair" x1={x(index)} x2={x(index)} y1={EQUITY.top} y2={HEIGHT - MARGIN.bottom} />}
        </svg>
        {index !== null && (
          <Tooltip x={x(index)} width={width}>
            <div>{curve.date[index]}</div>
            {plot.series.map((s) => (
              <div key={s.key}>
                <span class={`bt-key bt-key-${s.key}`} aria-hidden="true" />
                <b>{valueFormat(s.values[index])}</b> {s.label}
              </div>
            ))}
            <div>
              <b>{percent(curve.drawdown[index])}</b> 策略回撤
            </div>
          </Tooltip>
        )}
      </div>
      <details onToggle={(e) => setTable(e.currentTarget.open)}>
        <summary>資料表（每月最後交易日）</summary>
        {table && (
          <div class="bt-scroll bt-scroll-tall">
            <table class="bt-table">
              <thead>
                <tr>
                  <th>日期</th>
                  {plot.series.map((s) => (
                    <th key={s.key}>{s.label}</th>
                  ))}
                  <th>策略回撤</th>
                </tr>
              </thead>
              <tbody>
                {monthEnds(curve.date).map((i) => (
                  <tr key={i}>
                    <td>{curve.date[i]}</td>
                    {plot.series.map((s) => (
                      <td key={s.key}>{s.values[i] === null ? EMPTY : valueFormat(s.values[i])}</td>
                    ))}
                    <td>{percent(curve.drawdown[i])}</td>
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
