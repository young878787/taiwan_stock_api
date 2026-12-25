/** 每年盈利：策略與大盤並列的長條圖，加上完整表格。 */
import type { BacktestResultV2 } from "../../data";
import { BENCHMARK_LABEL, count, percent, percentagePoints, tone, twd } from "../format";
import { barPath, niceTicks } from "./axis";
import { MARGIN, Tooltip, useCursor, useWidth, YAxis } from "./plot";

const HEIGHT = 220;
const GAP = 2;
const MAX_BAR = 24;

type Year = BacktestResultV2["yearly"][number];
const yearLabel = (row: Year): string => `${row.year}${row.partial ? "（未滿一年）" : ""}`;

export function YearlyView({ yearly }: { yearly: readonly Year[] }) {
  const [box, width] = useWidth();
  const inner = Math.max(1, width - MARGIN.left - MARGIN.right);
  const slot = inner / yearly.length;
  const { index, handlers } = useCursor(yearly.length, (at) => Math.floor((at - MARGIN.left) / slot));
  const compared = yearly.some((row) => row.benchmark_return !== null);
  const all = yearly.flatMap((row) => [row.net_return, ...(row.benchmark_return === null ? [] : [row.benchmark_return])]);
  const ticks = niceTicks(Math.min(0, ...all), Math.max(0, ...all), 4);
  const [low, high] = [ticks[0] as number, ticks.at(-1) as number];
  const y = (v: number) => MARGIN.top + ((HEIGHT - MARGIN.top - MARGIN.bottom) * (high - v)) / (high - low);
  const bar = Math.max(2, Math.min(MAX_BAR, compared ? (slot * 0.7 - GAP) / 2 : slot * 0.5));
  const center = (i: number) => MARGIN.left + slot * (i + 0.5);
  const every = Math.ceil(34 / slot); // 年份擠不下就隔幾年標一次
  const row = index === null ? undefined : yearly[index];

  return (
    <section aria-label="每年盈利">
      <h3>每年盈利</h3>
      <figure class="bt-figure">
        <figcaption class="bt-legend">
          <b>年報酬</b>
          <span>
            <span class="bt-swatch bt-fill-equity" aria-hidden="true" />
            策略
          </span>
          {compared && (
            <span>
              <span class="bt-swatch bt-fill-benchmark" aria-hidden="true" />
              {BENCHMARK_LABEL}
            </span>
          )}
        </figcaption>
        <div class="bt-plot" ref={box}>
          <svg width={width} height={HEIGHT} role="img" aria-label="每年報酬長條圖；左右鍵逐年查看" {...handlers}>
            {index !== null && <rect class="bt-slot" x={MARGIN.left + slot * index} y={MARGIN.top} width={slot} height={HEIGHT - MARGIN.top - MARGIN.bottom} />}
            <YAxis ticks={ticks} y={y} width={width} format={(v) => percent(v, false, 0)} baseline={0} />
            {yearly.map((item, i) => (
              <g key={item.year}>
                <path class="bt-fill-equity" d={barPath(compared ? center(i) - GAP / 2 - bar : center(i) - bar / 2, bar, y(0), y(item.net_return))} />
                {item.benchmark_return !== null && <path class="bt-fill-benchmark" d={barPath(center(i) + GAP / 2, bar, y(0), y(item.benchmark_return))} />}
                {i % every === 0 && (
                  <text class="bt-tick" x={center(i)} y={HEIGHT - 6} text-anchor="middle">
                    {item.year}
                  </text>
                )}
              </g>
            ))}
          </svg>
          {row && index !== null && (
            <Tooltip x={center(index)} width={width}>
              <div>{yearLabel(row)}</div>
              <div>
                <span class="bt-swatch bt-fill-equity" aria-hidden="true" />
                <b>{percent(row.net_return, true)}</b> 策略（{twd(row.net_profit_twd, true)}）
              </div>
              {row.benchmark_return !== null && (
                <div>
                  <span class="bt-swatch bt-fill-benchmark" aria-hidden="true" />
                  <b>{percent(row.benchmark_return, true)}</b> 大盤
                </div>
              )}
            </Tooltip>
          )}
        </div>
      </figure>
      <div class="bt-scroll">
        <table class="bt-table">
          <thead>
            <tr>
              <th>年度</th>
              <th>淨損益</th>
              <th>策略</th>
              <th>大盤</th>
              <th>超額</th>
              <th>年內最大回撤</th>
              <th>完整交易</th>
            </tr>
          </thead>
          <tbody>
            {yearly.map((item) => (
              <tr key={item.year}>
                <td>{yearLabel(item)}</td>
                <td class={tone(item.net_profit_twd)}>{twd(item.net_profit_twd, true)}</td>
                <td class={tone(item.net_return)}>{percent(item.net_return, true)}</td>
                <td>{percent(item.benchmark_return, true)}</td>
                <td>{percentagePoints(item.excess_return)}</td>
                <td>{percent(item.max_drawdown)}</td>
                <td>{count(item.closed_trades, "筆")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
