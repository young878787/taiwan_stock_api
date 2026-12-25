/** 最佳化結果：樣本外的數字在前，樣本內只放對照、熱圖與排行。 */
import { useMemo, useState } from "preact/hooks";

import type { OptimizeResult, StrategyCatalog, TrialMetrics } from "../../data";
import { saveCsv, toCsv } from "../download";
import { BENCHMARK_LABEL, count, decimal, definition, EMPTY, percent, tone } from "../format";
import { EquityChart } from "../result/EquityChart";
import { Tile } from "../result/ResultView";
import { objectiveTitle, showObjective, showParams, showValue } from "./labels";
import { ParamHeatmap } from "./ParamHeatmap";
import type { Scalar } from "./space";

type Params = Record<string, Scalar>;
interface Props {
  name: string;
  result: OptimizeResult;
  catalog: StrategyCatalog;
  onRun(params: Params): void;
}

const PAGE = 50;
const multiple = (value: number | null | undefined): string => (value === null || value === undefined ? EMPTY : `${value.toFixed(2)} 倍`);

/** 這次結果不能直接相信的理由；沒有就回空陣列。 */
export function cautions(result: OptimizeResult): string[] {
  const { best, deflated_sharpe: deflated, stability, holdout_views: views, walk_forward: walk } = result;
  const out: string[] = [];
  if (!best) return ["沒有任何一組符合條件，請放寬最少交易筆數或最大回撤，或拉長期間。"];
  if (!best.holdout) out.push("沒有保留期，最佳組合沒有做過樣本外驗證。");
  else if (best.holdout_benchmark !== null && best.holdout.annual_return < best.holdout_benchmark) out.push("最佳組合在保留期輸給大盤。");
  if (walk && walk.benchmark_annual_return !== null && walk.metrics.annual_return < walk.benchmark_annual_return) out.push("滾動驗證輸給大盤。");
  if (deflated && !deflated.significant) {
    out.push(`折減後 Sharpe 沒有通過：試了 ${count(deflated.trials)} 組，純靠運氣也可能出現 ${decimal(deflated.expected_max)} 的 Sharpe。`);
  }
  if (stability?.warning) out.push("最佳點四周的參數表現差很多，可能只是碰巧。");
  if (views > 1) out.push(`你已經第 ${views} 次查看同一段保留期，它不再是全新的資料。`);
  return out;
}

function Comparison({ result, catalog }: { result: OptimizeResult; catalog: StrategyCatalog }) {
  const { best, walk_forward: walk, periods } = result;
  if (!best) return null;
  const columns: [string, string, TrialMetrics | null][] = [
    ["保留期（樣本外）", periods.holdout ? `${periods.holdout.start} ～ ${periods.holdout.end}` : "沒有保留", best.holdout],
    ["滾動驗證（樣本外）", walk ? `${walk.curve.date[0]} ～ ${walk.curve.date.at(-1)}` : "沒有做", walk?.metrics ?? null],
    ["搜尋期（樣本內）", `${periods.search.start} ～ ${periods.search.end}`, best.in_sample],
  ];
  const rows: [string, string, (m: TrialMetrics) => string][] = [
    ["annual_return", "年化報酬", (m) => percent(m.annual_return, true)],
    ["total_return", "總報酬", (m) => percent(m.total_return, true)],
    ["sharpe", "Sharpe", (m) => decimal(m.sharpe)],
    ["sortino", "Sortino", (m) => decimal(m.sortino)],
    ["calmar", "Calmar", (m) => decimal(m.calmar)],
    ["max_drawdown", "最大回撤", (m) => percent(m.max_drawdown)],
    ["profit_factor", "獲利因子", (m) => decimal(m.profit_factor)],
    ["closed_trades", "完整交易", (m) => count(m.closed_trades, "筆")],
  ];
  return (
    <section aria-label="樣本內外對照">
      <h3>樣本內外對照</h3>
      <p class="bt-note">樣本內是從很多組裡挑出來的，一定偏高；看樣本外掉了多少。滾動驗證每段用的參數不同，見下表。</p>
      <div class="bt-scroll">
        <table class="bt-table">
          <thead>
            <tr>
              <th>指標</th>
              {columns.map(([title, span]) => (
                <th key={title}>
                  {title}
                  <div class="bt-note">{span}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([id, label, show]) => (
              <tr key={id} title={definition(catalog, id)}>
                <td>{label}</td>
                {columns.map(([title, , metrics]) => (
                  <td key={title}>{metrics ? show(metrics) : EMPTY}</td>
                ))}
              </tr>
            ))}
            <tr>
              <td>同期大盤年化</td>
              <td>{percent(best.holdout_benchmark, true)}</td>
              <td>{percent(walk?.benchmark_annual_return, true)}</td>
              <td>{EMPTY}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}

function WalkForwardView({ result, catalog }: { result: OptimizeResult; catalog: StrategyCatalog }) {
  const { walk_forward: walk, axes, objective } = result;
  const curve = useMemo(() => {
    if (!walk) return null;
    let peak = 1;
    const drawdown = walk.curve.equity.map((v) => v / (peak = Math.max(peak, v)) - 1);
    return { ...walk.curve, buy_and_hold: null, drawdown };
  }, [walk]);
  if (!walk || !curve) return null;
  return (
    <section aria-label="滾動驗證">
      <h3>滾動驗證</h3>
      <EquityChart curve={curve} capital={1} title="各段樣本外接成一條（起點＝1）" axisFormat={(v) => String(Number(v.toFixed(2)))} valueFormat={multiple} />
      <div class="bt-scroll">
        <table class="bt-table">
          <thead>
            <tr>
              <th>測試期</th>
              <th>訓練期</th>
              <th>選出的參數</th>
              <th>訓練期目標值</th>
              <th>測試期報酬</th>
              <th>同期大盤</th>
              <th>完整交易</th>
            </tr>
          </thead>
          <tbody>
            {walk.windows.map((window) => (
              <tr key={window.test.start}>
                <td>
                  {window.test.start} ～ {window.test.end}
                </td>
                <td>
                  {window.train.start} ～ {window.train.end}
                </td>
                <td>{window.params ? axes.map((axis) => showValue(catalog, axis, (window.params as Params)[axis.path] as Scalar)).join("／") : "沒有合格的組合，空手"}</td>
                <td>{showObjective(objective, window.train_objective)}</td>
                <td class={tone(window.test_return)}>{percent(window.test_return, true)}</td>
                <td>{percent(window.test_benchmark_return, true)}</td>
                <td>{count(window.test_closed_trades, "筆")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p class="bt-note">參數依序為：{axes.map((axis) => axis.title).join("／")}。</p>
    </section>
  );
}

function Ranking({ result, catalog, onRun }: Pick<Props, "result" | "catalog" | "onRun">) {
  const { trials, axes, objective } = result;
  const [shown, setShown] = useState(PAGE);
  const save = () =>
    saveCsv(
      "optimization_trials.csv",
      toCsv([
        ["rank", ...axes.map((a) => a.path), "objective", "eligible", "total_return", "annual_return", "sharpe", "sortino", "calmar", "max_drawdown", "profit_factor", "closed_trades"],
        ...trials.map(({ rank, params, objective: value, eligible, metrics: m }) => [
          rank, ...axes.map((a) => params[a.path] as Scalar), value, eligible, m.total_return, m.annual_return, m.sharpe, m.sortino, m.calmar, m.max_drawdown, m.profit_factor, m.closed_trades,
        ]),
      ]),
    );
  return (
    <section aria-label="組合排行">
      <h3>組合排行（樣本內）</h3>
      <p class="bt-note">依搜尋期的目標（{objectiveTitle(objective)}）排序；不合條件的排在後面。「用這組參數回測」會跑整段期間，包含保留期。</p>
      <div class="bt-toolbar">
        <button type="button" onClick={save}>
          下載 CSV（{count(trials.length, "組")}）
        </button>
      </div>
      <div class="bt-scroll bt-scroll-tall">
        <table class="bt-table">
          <thead>
            <tr>
              <th>名次</th>
              {axes.map((axis) => (
                <th key={axis.path}>{axis.title}</th>
              ))}
              <th>年化</th>
              <th>Sharpe</th>
              <th>最大回撤</th>
              <th>獲利因子</th>
              <th>完整交易</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {trials.slice(0, shown).map(({ rank, params, eligible, metrics }) => (
              <tr key={rank}>
                <td>
                  {rank}
                  {!eligible && <span class="bt-note">（不合條件）</span>}
                </td>
                {axes.map((axis) => (
                  <td key={axis.path}>{showValue(catalog, axis, params[axis.path] as Scalar)}</td>
                ))}
                <td>{percent(metrics.annual_return, true)}</td>
                <td>{decimal(metrics.sharpe)}</td>
                <td>{percent(metrics.max_drawdown)}</td>
                <td>{decimal(metrics.profit_factor)}</td>
                <td>{count(metrics.closed_trades, "筆")}</td>
                <td>
                  <button type="button" aria-label={`用第 ${rank} 名的參數回測`} onClick={() => onRun(params)}>
                    用這組參數回測
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown < trials.length && (
        <button type="button" onClick={() => setShown(shown + PAGE)}>
          顯示更多（{shown}／{trials.length}）
        </button>
      )}
    </section>
  );
}

export function OptimizeResultView({ name, result, catalog, onRun }: Props) {
  const { best, walk_forward: walk, deflated_sharpe: deflated, stability, periods, objective, axes } = result;
  const warnings = cautions(result);
  const holdout = best?.holdout ?? null;
  return (
    <article aria-label="最佳化結果">
      <h2>{name || "參數最佳化"}</h2>
      <p class="bt-note">
        試了 {count(result.completed, "組")}
        {result.invalid > 0 && `（另有 ${count(result.invalid, "組")}參數互相矛盾，沒有跑）`}
        {result.partial && `，共 ${count(result.planned, "組")}，中途取消`}｜目標 {objectiveTitle(objective)}｜搜尋期 {periods.search.start} ～ {periods.search.end}
        ｜保留期 {periods.holdout ? `${periods.holdout.start} ～ ${periods.holdout.end}` : "沒有"}｜報酬已扣成本｜資料版本 {result.data_version}
      </p>
      {warnings.length > 0 && (
        <ul class="bt-warn" aria-label="注意">
          {warnings.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      )}
      {best && (
        <p>
          <b>最佳組合：</b>
          {showParams(catalog, axes, best.params)}{" "}
          <button type="button" onClick={() => onRun(best.params)}>
            用這組參數回測
          </button>
        </p>
      )}
      <dl class="bt-headline">
        <Tile
          label="保留期年化（樣本外）"
          value={percent(holdout?.annual_return, true)}
          note={`大盤 ${percent(best?.holdout_benchmark, true)}`}
          hint="最佳組合在保留期的年化報酬；保留期沒有參與挑選"
          class={tone(holdout?.annual_return)}
        />
        <Tile label="保留期 Sharpe" value={decimal(holdout?.sharpe)} note={`樣本內 ${decimal(best?.in_sample.sharpe)}`} hint={definition(catalog, "sharpe")} />
        <Tile
          label="滾動驗證年化（樣本外）"
          value={percent(walk?.metrics.annual_return, true)}
          note={walk ? `大盤 ${percent(walk.benchmark_annual_return, true)}` : "沒有做"}
          hint="每段用前幾年挑參數、測下一年，各段接起來的年化報酬"
          class={tone(walk?.metrics.annual_return)}
        />
        <Tile
          label="折減後 Sharpe"
          value={deflated ? percent(deflated.probability, false, 1) : EMPTY}
          note={deflated ? `${deflated.significant ? "通過" : "未通過"}（門檻 95%）｜運氣門檻 ${decimal(deflated.expected_max)}` : "無法計算"}
          hint="把試驗次數與報酬分布算進去後，真實 Sharpe 高於運氣門檻的機率（Bailey 與 López de Prado）"
        />
        <Tile label="保留期最大回撤" value={percent(holdout?.max_drawdown)} note={`樣本內 ${percent(best?.in_sample.max_drawdown)}`} hint={definition(catalog, "max_drawdown")} />
        <Tile label="保留期完整交易" value={count(holdout?.closed_trades, "筆")} note={`樣本內 ${count(best?.in_sample.closed_trades, "筆")}`} hint={definition(catalog, "closed_trades")} />
        <Tile
          label="相鄰參數中位數"
          value={showObjective(objective, stability?.neighbor_median ?? null)}
          note={stability ? `最佳 ${showObjective(objective, stability.best)}｜相鄰 ${count(stability.neighbors, "組")}` : "沒有最佳組合"}
          hint="每個參數各差一格的組合，目標值的中位數；不到最佳值的一半或為負就警告"
        />
        <Tile label="查看保留期" value={result.holdout_views > 0 ? `第 ${result.holdout_views} 次` : EMPTY} hint="你對同一個宇宙、重疊的保留期做過幾次最佳化；看越多次越不可信" />
      </dl>
      <Comparison result={result} catalog={catalog} />
      <WalkForwardView result={result} catalog={catalog} />
      <ParamHeatmap result={result} catalog={catalog} />
      <Ranking result={result} catalog={catalog} onRun={onRun} />
      <section aria-label="限制事項">
        <h3>限制事項</h3>
        <ul>
          {result.limitations.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
        <p class="bt-note">對照基準：{BENCHMARK_LABEL}。</p>
      </section>
    </article>
  );
}
