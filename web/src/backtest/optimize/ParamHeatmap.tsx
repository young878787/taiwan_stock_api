/** 參數熱圖：看最佳點四周是不是也好。格子裡直接寫數字，顏色只是輔助；正紅負綠。 */
import { useMemo, useState } from "preact/hooks";

import type { OptimizeResult, StrategyCatalog } from "../../data";
import { EMPTY } from "../format";
import { buildGrid, shade } from "./grid";
import { showObjective, showValue } from "./labels";

type View = "value" | "around";

export function ParamHeatmap({ result, catalog }: { result: OptimizeResult; catalog: StrategyCatalog }) {
  const { axes, trials, objective, best } = result;
  const [chosen, setChosen] = useState<[number, number]>([0, 1]);
  const [view, setView] = useState<View>("value");
  const x = axes[chosen[0]] as OptimizeResult["axes"][number];
  const y = axes.length > 1 ? axes[chosen[1]] : undefined;
  const grid = useMemo(() => buildGrid(trials, x, y), [trials, x, y]);
  const largest = grid.flat().reduce((most, cell) => Math.max(most, Math.abs(cell.value ?? 0)), 0);
  const pick = (which: 0 | 1, index: number) => {
    // 選到另一軸正在用的參數時兩軸對調
    const other = chosen[1 - which] === index ? (chosen[which] as number) : (chosen[1 - which] as number);
    setChosen(which === 0 ? [index, other] : [other, index]);
  };
  const axisSelect = (which: 0 | 1, label: string) => (
    <label>
      {label}{" "}
      <select value={String(chosen[which])} onChange={(e) => pick(which, Number(e.currentTarget.value))}>
        {axes.map((axis, i) => (
          <option key={axis.path} value={String(i)}>
            {axis.title}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <section aria-label="參數熱圖">
      <h3>參數熱圖（樣本內）</h3>
      <p class="bt-note">
        最佳點四周也好才可靠；只有一格特別好，多半是運氣。
        {axes.length > 2 && "每格是其餘參數各種組合的中位數。"}
      </p>
      <div class="bt-toolbar">
        {axes.length > 1 && axisSelect(0, "橫軸")}
        {axes.length > 1 && axisSelect(1, "縱軸")}
        <label>
          顯示{" "}
          <select value={view} onChange={(e) => setView(e.currentTarget.value as View)}>
            <option value="value">目標值</option>
            <option value="around">相鄰格的中位數</option>
          </select>
        </label>
      </div>
      <div class="bt-scroll bt-scroll-tall">
        <table class="bt-heatmap">
          {!y && <caption class="bt-note">{x.title}</caption>}
          <thead>
            <tr>
              <th />
              {x.values.map((u) => (
                <th key={String(u)} scope="col">
                  {showValue(catalog, x, u)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {grid.map((row, r) => {
              const v = y?.values[r];
              return (
                <tr key={String(v)}>
                  <th scope="row">{y && v !== undefined ? showValue(catalog, y, v) : ""}</th>
                  {row.map((cell, c) => {
                    const u = x.values[c] as number | string | boolean;
                    const isBest = best !== null && best.params[x.path] === u && (!y || best.params[y.path] === v);
                    const shown = cell[view];
                    const level = shade(shown, largest);
                    const heat = level === 0 ? "" : `bt-heat-${level > 0 ? "up" : "down"}-${Math.abs(level)}`;
                    const where = `${x.title} ${showValue(catalog, x, u)}${y && v !== undefined ? `、${y.title} ${showValue(catalog, y, v)}` : ""}`;
                    return (
                      <td
                        key={String(u)}
                        class={isBest ? `${heat} bt-best` : heat}
                        title={`${where}：${showObjective(objective, cell.value)}（${cell.trials} 組）；相鄰中位數 ${showObjective(objective, cell.around)}${isBest ? "；最佳組合" : ""}`}
                      >
                        {shown === null ? EMPTY : showObjective(objective, shown)}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {best && <p class="bt-note">外框＝最佳組合所在的格子；「—」＝沒有試或沒有交易。</p>}
    </section>
  );
}
