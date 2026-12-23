/** 回測結果頁：淨績效為主，毛與基準為輔；限制事項固定顯示。 */
import type { BacktestResult, StrategySpec } from "../data";
import { EquityChart } from "./EquityChart";
import {
  CATEGORY_LABELS,
  HELD_LABEL,
  METRICS,
  percent,
  percentagePoints,
  rate,
  RETURN_BASIS,
  twd,
} from "./format";
import { TradesTable } from "./TradesTable";

const TRADING_DAYS = 252;
const HEADLINE = ["total_return", "annual_return", "max_drawdown", "sharpe"];

function Metrics({ result }: { result: BacktestResult }) {
  const { net, gross, buy_and_hold: held, benchmark, excess_annual_return_net: excess } = result.metrics;
  const short = result.period.bars < TRADING_DAYS;
  return (
    <section aria-label="績效">
      <h3>淨績效（含手續費、證交稅與滑價）</h3>
      <dl class="bt-headline">
        {METRICS.filter((m) => HEADLINE.includes(m.key)).map((m) => (
          <div key={m.key} title={m.definition}>
            <dt>{m.label}</dt>
            <dd>{m.format(net[m.key])}</dd>
          </div>
        ))}
        <div title="淨年化報酬 − 基準年化報酬。">
          <dt>超額年化（淨 − 基準）</dt>
          <dd>{percentagePoints(excess)}</dd>
        </div>
      </dl>
      {short && (
        <p class="bt-warn">
          樣本不足一年（{result.period.bars} 個交易日）：年化報酬、年化波動與 Sharpe 不具參考意義。
        </p>
      )}
      {benchmark === null && <p class="bt-warn">基準從缺（原因見限制事項），無法判斷是否勝過大盤。</p>}
      {result.conventions.benchmark === "equal_weight_fallback" && (
        <p class="bt-warn">基準為宇宙等權（非 TAIEX 報酬指數），超額報酬不可與一般口徑比較。</p>
      )}
      <div class="bt-scroll">
        <table class="bt-table bt-metrics">
          <thead>
            <tr>
              <th>指標</th>
              <th>淨（含成本）</th>
              <th title="只回答訊號有沒有 alpha，不代表能不能賺">毛（免成本）</th>
              {held && <th>{HELD_LABEL}</th>}
              <th>TAIEX 報酬指數（含息）</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map((m) => (
              <tr key={m.key}>
                <th scope="row" title={m.definition}>
                  {m.label}
                </th>
                <td class="bt-primary">{m.format(net[m.key])}</td>
                <td>{m.format(gross[m.key])}</td>
                {held && <td>{m.format(held[m.key])}</td>}
                <td>{benchmark ? m.format(benchmark[m.key]) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {held && (
        <p class="bt-note">
          {HELD_LABEL}：期間第一個交易日收盤買進、損益自次日起；價格、期間、成本表與策略相同（已扣買進手續費與滑價），期末不賣出、不計出場成本，與策略期末仍持倉時的處理一致。
        </p>
      )}
      <details class="bt-definitions">
        <summary>指標定義</summary>
        <dl>
          {METRICS.map((m) => (
            <div key={m.key}>
              <dt>{m.label}</dt>
              <dd>{m.definition}</dd>
            </div>
          ))}
        </dl>
        <p>毛績效只用來判斷訊號有沒有 alpha；能不能交易一律看淨績效。</p>
      </details>
    </section>
  );
}

function Costs({ costs, returns }: { costs: BacktestResult["costs_applied"]; returns: BacktestResult["conventions"]["returns"] }) {
  return (
    <section aria-label="成本與口徑">
      <h3>套用的交易成本</h3>
      <div class="bt-scroll">
        <table class="bt-table">
          <thead>
            <tr>
              <th>生效期間</th>
              <th>手續費（單邊）</th>
              <th>證交稅（賣出）</th>
              <th>滑價（單邊）</th>
              <th>法規狀態</th>
            </tr>
          </thead>
          <tbody>
            {costs.map((cost) => (
              <tr key={cost.effective_from}>
                <td>
                  {cost.effective_from} ～ {cost.effective_to ?? "今"}
                </td>
                <td>{rate(cost.commission_rate)}</td>
                <td>{rate(cost.sell_tax_rate)}</td>
                <td>{cost.slippage_bps ?? 0} 基點</td>
                <td>{cost.status === "enacted" ? "已施行法規" : "立法中（假設）"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p class="bt-note">
        口徑：t 日收盤訊號、t 日收盤（盤後定價 14:30 撮合）成交、t+1 日起計損益；報酬以{RETURN_BASIS[returns]}計；只做多、全額進出。
      </p>
    </section>
  );
}

export function ResultView({ result, spec }: { result: BacktestResult; spec: StrategySpec | undefined }) {
  const capital = spec?.initial_capital_twd ?? 1_000_000;
  const final = result.equity.net[result.equity.net.length - 1] ?? 1;
  return (
    <div class="bt-result">
      <header>
        <h2>
          {result.symbol}（{CATEGORY_LABELS[result.category]}）回測結果
        </h2>
        <p class="bt-note">
          期間 {result.period.start} ～ {result.period.end}（{result.period.bars} 個交易日）｜資料版本 {result.data_version}
          ｜規格雜湊 {result.spec_hash.slice(0, 12)}
        </p>
      </header>
      <section class="bt-limitations" aria-label="限制事項">
        <h3>限制事項（解讀數字前請先讀）</h3>
        <ul>
          {result.limitations.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>
      <Metrics result={result} />
      <p class="bt-note">
        以本金 {twd(capital)} 換算：期末淨值 {twd(capital * final)}（淨總報酬 {percent(result.metrics.net.total_return, true)}
        ；未計最低手續費與整張限制）。
      </p>
      <EquityChart equity={result.equity} />
      <Costs costs={result.costs_applied} returns={result.conventions.returns} />
      <TradesTable trades={result.trades} returns={result.conventions.returns} />
    </div>
  );
}
