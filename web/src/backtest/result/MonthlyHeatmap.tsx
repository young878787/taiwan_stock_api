/** 月報酬熱圖：格子裡直接寫數字，顏色只是輔助；漲紅跌綠、零為底色，分四級。 */
import { useState } from "preact/hooks";

import type { BacktestResultV2 } from "../../data";
import { EMPTY, percent } from "../format";

type Month = BacktestResultV2["monthly"][number];
type View = "net" | "benchmark" | "excess";

const VIEWS: [View, string][] = [
  ["net", "策略"],
  ["benchmark", "大盤"],
  ["excess", "策略 − 大盤"],
];
const STEPS = [0.02, 0.05, 0.1];
const MONTHS = Array.from({ length: 12 }, (_, i) => i + 1);

const pick = (row: Month, view: View): number | null => {
  if (view === "net") return row.net_return;
  if (row.benchmark_return === null) return null;
  return view === "benchmark" ? row.benchmark_return : row.net_return - row.benchmark_return;
};

/** 顏色級數：0＝底色，正負各四級。 */
export const heat = (value: number | null): number => {
  if (value === null || Math.abs(value) < 0.0005) return 0;
  return Math.sign(value) * (1 + STEPS.filter((step) => Math.abs(value) >= step).length);
};
const heatClass = (value: number | null): string => {
  const level = heat(value);
  return level === 0 ? "" : `bt-heat-${level > 0 ? "up" : "down"}-${Math.abs(level)}`;
};

export function MonthlyHeatmap({ monthly }: { monthly: readonly Month[] }) {
  const [view, setView] = useState<View>("net");
  const years = [...new Set(monthly.map((row) => row.year))];
  const cells = new Map(monthly.map((row) => [`${row.year}-${row.month}`, row]));
  const hint = (row: Month) =>
    `${row.year} 年 ${row.month} 月：策略 ${percent(row.net_return, true)}、大盤 ${percent(row.benchmark_return, true)}`;
  return (
    <section aria-label="月報酬">
      <h3>月報酬</h3>
      <div class="bt-toolbar">
        <label>
          顯示{" "}
          <select value={view} onChange={(e) => setView(e.currentTarget.value as View)}>
            {VIEWS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <span class="bt-legend" aria-label="色階">
          {[-4, -3, -2, -1, 1, 2, 3, 4].map((level) => (
            <span key={level} class={`bt-heat-key bt-heat-${level > 0 ? "up" : "down"}-${Math.abs(level)}`}>
              {level === -4 ? "≤ -10%" : level === 4 ? "≥ +10%" : ""}
            </span>
          ))}
        </span>
      </div>
      <div class="bt-scroll">
        <table class="bt-heatmap">
          <thead>
            <tr>
              <th>年度</th>
              {MONTHS.map((month) => (
                <th key={month}>{month} 月</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {years.map((year) => (
              <tr key={year}>
                <th scope="row">{year}</th>
                {MONTHS.map((month) => {
                  const row = cells.get(`${year}-${month}`);
                  const value = row ? pick(row, view) : null;
                  return (
                    <td key={month} class={heatClass(value)} title={row && hint(row)}>
                      {row ? (value === null ? EMPTY : percent(value, true, 1)) : ""}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
