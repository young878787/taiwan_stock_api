/** 交易明細：成交價為原始價，報酬的價格口徑依結果的 `conventions.returns`。 */
import type { BacktestResult } from "../data";
import { percent, price, RETURN_BASIS } from "./format";

interface TradesTableProps {
  trades: BacktestResult["trades"];
  returns: BacktestResult["conventions"]["returns"];
}

export function TradesTable({ trades, returns }: TradesTableProps) {
  return (
    <section aria-label="交易明細">
      <h3>交易明細（{trades.length} 筆）</h3>
      <p class="bt-note">成交價為原始價（訊號日收盤，盤後定價口徑）；報酬以{RETURN_BASIS[returns]}計，淨報酬已扣成本。</p>
      {trades.length === 0 ? (
        <p>期間內沒有任何進場。</p>
      ) : (
        <div class="bt-scroll bt-scroll-tall">
          <table class="bt-table">
            <thead>
              <tr>
                <th>進場日</th>
                <th>進場價（元）</th>
                <th>出場日</th>
                <th>出場價（元）</th>
                <th>持有交易日</th>
                <th>毛報酬</th>
                <th>淨報酬</th>
                <th>狀態</th>
              </tr>
            </thead>
            <tbody>
              {trades.map((trade) => (
                <tr key={trade.entry_date}>
                  <td>{trade.entry_date}</td>
                  <td>{price(trade.entry_price_raw)}</td>
                  <td>{trade.exit_date ?? "—"}</td>
                  <td>{price(trade.exit_price_raw)}</td>
                  <td>{trade.holding_days}</td>
                  <td>{percent(trade.return_gross, true)}</td>
                  <td>{percent(trade.return_net, true)}</td>
                  <td>{trade.status === "open" ? "持倉中（以最後收盤標記，未計出場成本）" : "已出場"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
