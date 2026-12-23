/** 部位規劃的試算：未含成本，另列依成本表估的手續費與證交稅。 */
import type { PositionSummary } from "../../chart";
import { thousands } from "../../chart/model/drawing/position";
import type { SymbolMeta } from "../../data";
import { estimateNet } from "../format/cost";
import { priceText } from "./tools";

const amount = (value: number) => `${thousands(value)} 元`;
/** 台北日期（成本表依成交日查）。 */
const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei" }).format(new Date());

export function PositionTable({ summary, category }: { summary: PositionSummary; category: SymbolMeta["category"] }) {
  const net = estimateNet(summary, category, today());
  return (
    <div class="position" role="group" aria-label="部位試算">
      {summary.problem && <p role="alert">{summary.problem}</p>}
      <table>
        <caption>未含成本</caption>
        <tbody>
          <tr>
            <th>進場</th>
            <td>{priceText(summary.entry)}</td>
          </tr>
          <tr>
            <th>目標</th>
            <td>{priceText(summary.target)}</td>
          </tr>
          <tr>
            <th>停損</th>
            <td>{priceText(summary.stop)}</td>
          </tr>
          <tr>
            <th>進場金額</th>
            <td>{amount(summary.amountTwd)}</td>
          </tr>
          <tr>
            <th>停損虧損</th>
            <td>{amount(summary.riskTwd)}</td>
          </tr>
          <tr>
            <th>目標獲利</th>
            <td>{amount(summary.rewardTwd)}</td>
          </tr>
          <tr>
            <th>風報比</th>
            <td>{summary.riskReward?.toFixed(2) ?? "—"}</td>
          </tr>
        </tbody>
      </table>
      {net && !summary.problem && (
        <table>
          <caption>含手續費、證交稅（估算）</caption>
          <tbody>
            <tr>
              <th>停損虧損</th>
              <td>{amount(net.risk)}</td>
            </tr>
            <tr>
              <th>目標獲利</th>
              <td>{amount(net.reward)}</td>
            </tr>
            <tr>
              <th>風報比</th>
              <td>{net.riskReward?.toFixed(2) ?? "—"}</td>
            </tr>
          </tbody>
        </table>
      )}
      {net && (
        <p class="muted">
          假設：手續費 {(net.commissionRate * 100).toFixed(4)}%（未折讓、每邊最低 20 元）、賣出證交稅 {(net.taxRate * 100).toFixed(2)}
          %（以今天的稅率計
          {net.pending && "；該稅率尚未完成立法，為保守假設"}）。不含滑價與融資融券費用。
        </p>
      )}
    </div>
  );
}
