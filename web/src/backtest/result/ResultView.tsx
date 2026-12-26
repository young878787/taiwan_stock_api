/** 回測結果頁：數字列、權益與回撤、逐年逐月、進出場、明細，最後是成本、限制與資料異常。 */
import { useEffect, useRef, useState } from "preact/hooks";

import type { ThemeName } from "../../chart";
import { describeError, type BacktestResult, type BarsLoader, type StrategyCatalog } from "../../data";
import {
  BENCHMARK_LABEL,
  CATEGORY_LABELS,
  count,
  decimal,
  definition,
  EXIT_LABELS,
  HELD_LABEL,
  percent,
  percentagePoints,
  price,
  rate,
  RETURN_BASIS,
  tone,
  twd,
  type Trade,
} from "../format";
import type { Job } from "../job";
import { EquityChart } from "./EquityChart";
import { MonthlyHeatmap } from "./MonthlyHeatmap";
import { TradeChart, type CreateChart, type Focus } from "./TradeChart";
import { loadTrades, type TradesApi } from "./trades";
import { TradesTable, type TradesState } from "./TradesTable";
import { YearlyView } from "./YearlyView";

const YEAR = 252;
const MAX_ANOMALIES = 200;

interface TileProps {
  label: string;
  value: string;
  note?: string;
  hint: string;
  class?: string;
}

export function Tile({ label, value, note, hint, class: extra = "" }: TileProps) {
  return (
    <div title={hint}>
      <dt>{label}</dt>
      <dd class={extra}>{value}</dd>
      {note && <dd class="bt-note">{note}</dd>}
    </div>
  );
}

function Headline({ result, catalog }: { result: BacktestResult; catalog: StrategyCatalog }) {
  const { net, benchmark, excess_annual_return: excess } = result.metrics;
  const { orders } = result;
  const hint = (id: string) => definition(catalog, id);
  return (
    <dl class="bt-headline">
      <Tile label="淨損益" value={twd(net.net_profit_twd, true)} note={`期初 ${twd(result.capital_twd)}`} hint={hint("net_profit_twd")} class={tone(net.net_profit_twd)} />
      <Tile label="總報酬" value={percent(net.total_return, true)} note={benchmark ? `大盤 ${percent(benchmark.total_return, true)}` : "大盤從缺"} hint={hint("total_return")} class={tone(net.total_return)} />
      <Tile label="年化報酬" value={percent(net.annual_return, true)} note={benchmark ? `大盤 ${percent(benchmark.annual_return, true)}` : "大盤從缺"} hint={hint("annual_return")} class={tone(net.annual_return)} />
      <Tile label="相對大盤超額（年化）" value={percentagePoints(excess)} note="對 TAIEX 報酬指數（含息）" hint={hint("excess_annual_return")} />
      <Tile label="Sharpe" value={decimal(net.sharpe)} note={benchmark ? `大盤 ${decimal(benchmark.sharpe)}` : "大盤從缺"} hint={hint("sharpe")} />
      <Tile label="最大回撤" value={percent(net.max_drawdown)} note={benchmark ? `大盤 ${percent(benchmark.max_drawdown)}` : "大盤從缺"} hint={hint("max_drawdown")} />
      <Tile
        label="總單量"
        value={count(orders.buy_orders + orders.sell_orders, "單")}
        note={`買 ${count(orders.buy_orders)}、賣 ${count(orders.sell_orders)}｜完整交易 ${count(orders.closed_trades, "筆")}`}
        hint="實際成交的買單加賣單；一次買進或賣出算一單，不是股數"
      />
      <Tile label="逐筆勝率" value={percent(orders.win_rate)} note={`獲利因子 ${decimal(orders.profit_factor)}`} hint={hint("win_rate")} />
    </dl>
  );
}

/** 沒有對照值的欄位顯示「—」。 */
function MetricsTable({ result, catalog }: { result: BacktestResult; catalog: StrategyCatalog }) {
  const { net, benchmark, buy_and_hold: held } = result.metrics;
  const { orders } = result;
  type Shared = "total_return" | "annual_return" | "sharpe" | "sortino" | "volatility" | "max_drawdown" | "longest_drawdown_days" | "calmar";
  const signed = (v: number | null) => percent(v, true);
  const plain = (v: number | null) => percent(v);
  const days = (v: number | null) => count(v, "天");
  const shared: [Shared, (value: number | null) => string][] = [
    ["total_return", signed],
    ["annual_return", signed],
    ["sharpe", decimal],
    ["sortino", decimal],
    ["volatility", plain],
    ["max_drawdown", plain],
    ["longest_drawdown_days", days],
    ["calmar", decimal],
  ];
  const own: [string, string][] = [
    ["profit_factor", decimal(orders.profit_factor)],
    ["avg_holding_days", orders.avg_holding_days === null ? "—" : `${orders.avg_holding_days.toFixed(1)} 個交易日`],
    ["exposure", percent(net.exposure)],
    ["turnover_annual", `${net.turnover_annual.toFixed(2)} 倍`],
    ["total_cost_twd", twd(net.total_cost_twd)],
  ];
  const title = (id: string) => catalog.metrics.find((m) => m.id === id)?.title ?? id;
  return (
    <details>
      <summary>全部指標與定義</summary>
      <div class="bt-scroll">
        <table class="bt-table bt-definitions">
          <thead>
            <tr>
              <th>指標</th>
              <th>策略（扣成本）</th>
              <th>{BENCHMARK_LABEL}</th>
              {held && <th>{HELD_LABEL}</th>}
              <th>定義</th>
            </tr>
          </thead>
          <tbody>
            {shared.map(([key, format]) => (
              <tr key={key}>
                <th scope="row">{title(key)}</th>
                <td>{format(net[key])}</td>
                <td>{format(benchmark?.[key] ?? null)}</td>
                {held && <td>{format(held[key])}</td>}
                <td>{definition(catalog, key)}</td>
              </tr>
            ))}
            {own.map(([key, value]) => (
              <tr key={key}>
                <th scope="row">{title(key)}</th>
                <td>{value}</td>
                <td>—</td>
                {held && <td>—</td>}
                <td>{definition(catalog, key)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {held && <p class="bt-note">{HELD_LABEL}：與策略同一天、同樣成交時點買進，期末不賣出；股利再投入，已扣買進成本。</p>}
    </details>
  );
}

function OrdersAndCosts({ result }: { result: BacktestResult }) {
  const { orders, metrics, costs_applied: costs, exit_reasons: reasons, conventions } = result;
  const { net } = metrics;
  return (
    <section aria-label="買賣單與成本">
      <h3>買賣單與成本</h3>
      <dl class="bt-facts">
        <div>
          <dt>沒買成：現金不足</dt>
          <dd>{count(orders.unfilled_cash, "次")}</dd>
        </div>
        <div>
          <dt>沒買成：每檔金額不足一個交易單位</dt>
          <dd>{count(orders.unfilled_lot, "次")}</dd>
        </div>
        {conventions.price_limits && (
          <>
            <div>
              <dt>沒買成：漲停</dt>
              <dd>{count(orders.unfilled_limit_up ?? 0, "次")}</dd>
            </div>
            <div>
              <dt>跌停延後賣出</dt>
              <dd>{count(orders.delayed_limit_down ?? 0, "筆")}</dd>
            </div>
          </>
        )}
        <div>
          <dt>期末仍持有</dt>
          <dd>{count(orders.open_positions, "檔")}</dd>
        </div>
        <div>
          <dt>手續費</dt>
          <dd>{twd(net.commission_twd)}</dd>
        </div>
        <div>
          <dt>證交稅</dt>
          <dd>{twd(net.tax_twd)}</dd>
        </div>
        <div>
          <dt>滑價</dt>
          <dd>{twd(net.slippage_twd)}</dd>
        </div>
      </dl>
      <p class="bt-note">同一檔連續幾天觸發而沒買成，只算一次。</p>
      {reasons.length > 0 && (
        <div class="bt-scroll">
          <table class="bt-table">
            <thead>
              <tr>
                <th>出場原因</th>
                <th>筆數</th>
                <th>損益合計</th>
              </tr>
            </thead>
            <tbody>
              {reasons.map((item) => (
                <tr key={item.reason}>
                  <td>{EXIT_LABELS[item.reason]}</td>
                  <td>{count(item.count)}</td>
                  <td class={tone(item.net_profit_twd)}>{twd(item.net_profit_twd, true)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div class="bt-scroll">
        <table class="bt-table">
          <thead>
            <tr>
              <th>套用的費率</th>
              <th>生效期間</th>
              <th>手續費（單邊，已打折）</th>
              <th>最低手續費</th>
              <th>證交稅（賣出）</th>
              <th>滑價（單邊）</th>
              <th>法規狀態</th>
            </tr>
          </thead>
          <tbody>
            {costs.map((cost) => (
              <tr key={`${cost.category}-${cost.effective_from}`}>
                <td>{CATEGORY_LABELS[cost.category]}</td>
                <td>
                  {cost.effective_from} ～ {cost.effective_to ?? "今"}
                </td>
                <td>{rate(cost.commission_rate)}</td>
                <td>{cost.min_commission_twd} 元</td>
                <td>{rate(cost.sell_tax_rate)}</td>
                <td>{cost.slippage_bps} 基點</td>
                <td>{cost.status === "enacted" ? "已施行" : "尚未定案（假設）"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const ANOMALY = { limit: "超過當時漲跌幅上限，又沒有除權息或減資紀錄", relisted: "停止交易很久後恢復，價格不連續" } as const;

function Anomalies({ items }: { items: BacktestResult["anomalies"] }) {
  if (items.length === 0) return null;
  const held = items.filter((item) => item.held).length;
  return (
    <section aria-label="資料異常">
      <h3>資料異常（{count(items.length, "筆")}）</h3>
      <p class="bt-note">
        這些價格跳動查不到原因，當天報酬以 0 計，不會變成獲利或虧損。{held > 0 ? `其中 ${held} 筆發生在持有期間。` : "都不在持有期間。"}
      </p>
      <div class="bt-scroll bt-scroll-short">
        <table class="bt-table">
          <thead>
            <tr>
              <th>代碼</th>
              <th>日期</th>
              <th>前一日收盤</th>
              <th>當日收盤</th>
              <th>跳動幅度</th>
              <th>當時持有</th>
              <th>原因</th>
            </tr>
          </thead>
          <tbody>
            {items.slice(0, MAX_ANOMALIES).map((item) => (
              <tr key={`${item.symbol}-${item.date}`}>
                <td>{item.symbol}</td>
                <td>{item.date}</td>
                <td>
                  {price(item.prev_close)}（{item.prev_date}）
                </td>
                <td>{price(item.close)}</td>
                <td>{percent(item.adjusted_return, true)}</td>
                <td>{item.held ? "是" : "否"}</td>
                <td>{ANOMALY[item.reason]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {items.length > MAX_ANOMALIES && <p class="bt-note">只列前 {MAX_ANOMALIES} 筆，有持有的排在前面。</p>}
    </section>
  );
}

export interface ResultViewProps {
  api: TradesApi;
  job: Job;
  result: BacktestResult;
  catalog: StrategyCatalog;
  /** 省略時不顯示 K 線。 */
  loader: BarsLoader | undefined;
  createChart: CreateChart;
  theme: ThemeName;
}

export function ResultView({ api, job, result, catalog, loader, createChart, theme }: ResultViewProps) {
  const first = result.symbols[0]?.symbol;
  const [focus, setFocus] = useState<Focus | null>(first ? { symbol: first, date: null } : null);
  const [trades, setTrades] = useState<TradesState | null>(null);
  const [loaded, setLoaded] = useState(0);
  const [error, setError] = useState("");
  const chart = useRef<HTMLDivElement>(null);
  const limits = useRef<HTMLElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    loadTrades(api, job.job_id, controller.signal, setLoaded).then(setTrades, (reason: unknown) => controller.signal.aborted || setError(describeError(reason)));
    return () => controller.abort();
  }, [api, job.job_id]);

  const show = (trade: Trade) => {
    setFocus({ symbol: trade.symbol, date: trade.entry_date });
    chart.current?.scrollIntoView({ block: "start" });
  };
  const execution = catalog.executions.find((e) => e.id === result.conventions.execution)?.title;

  return (
    <div class="bt-result">
      <header>
        <h2>{job.name || result.universe.label}</h2>
        <p class="bt-note">
          {result.period.start} ～ {result.period.end}（{count(result.period.bars, "個交易日")}）｜宇宙 {result.universe.label}：
          {count(result.universe.symbols, "檔")}有資格、{count(result.universe.traded, "檔")}買過｜{execution}成交｜報酬以{RETURN_BASIS[result.conventions.returns]}計、已扣成本
          ｜資料版本 {result.data_version}｜設定雜湊 {result.spec_hash.slice(0, 12)}
        </p>
      </header>
      <div class="bt-warn">
        {result.conventions.price_limits ? "已模擬漲跌停（漲停不買、跌停延後賣），未考慮單量；" : "策略觸發就視為成交，未考慮漲跌停與單量；"}
        {result.period.bars < YEAR && "期間不到一年，年化與 Sharpe 不具參考意義；"}
        {!result.metrics.benchmark && "大盤報酬指數從缺，無法判斷是否勝過大盤；"}
        <button type="button" class="bt-link" onClick={() => limits.current?.scrollIntoView({ block: "start" })}>
          看完整的 {result.limitations.length} 條限制
        </button>
      </div>
      <Headline result={result} catalog={catalog} />
      <MetricsTable result={result} catalog={catalog} />
      <EquityChart curve={result.curve} capital={result.capital_twd} />
      <YearlyView yearly={result.yearly} />
      <MonthlyHeatmap monthly={result.monthly} />
      <div ref={chart}>
        {loader && focus && (
          <TradeChart api={api} jobId={job.job_id} result={result} focus={focus} onFocus={setFocus} loader={loader} createChart={createChart} theme={theme} />
        )}
      </div>
      <TradesTable trades={trades} loaded={loaded} error={error} reasons={result.exit_reasons} fileName={`回測交易_${result.period.start}_${result.period.end}_${job.job_id.slice(0, 8)}.csv`} onShow={show} />
      <OrdersAndCosts result={result} />
      <section aria-label="限制事項" ref={limits}>
        <h3>限制事項</h3>
        <ul>
          {result.limitations.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>
      <Anomalies items={result.anomalies} />
    </div>
  );
}
