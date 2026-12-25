/** 交易明細：可篩選、排序、匯出 CSV；點一筆就在 K 線上看。 */
import { useMemo, useState } from "preact/hooks";

import type { BacktestResultV2 } from "../../data";
import { saveCsv, toCsv } from "../download";
import { count, EXIT_LABELS, exitLabel, percent, price, tone, twd, type Trade } from "../format";
import { filterTrades, MAX_ROWS, sortTrades, tradeRows, type Sort, type SortKey, type TradeFilter } from "./trades";

const PAGE = 100;
const OUTCOMES: [TradeFilter["outcome"], string][] = [
  ["", "全部"],
  ["win", "獲利"],
  ["loss", "虧損"],
  ["open", "持倉中"],
];

export interface TradesState {
  total: number;
  items: Trade[];
}

interface TradesTableProps {
  trades: TradesState | null;
  /** 載入中已經拿到幾筆。 */
  loaded: number;
  error: string;
  reasons: BacktestResultV2["exit_reasons"];
  fileName: string;
  onShow(trade: Trade): void;
}

export function TradesTable({ trades, loaded, error, reasons, fileName, onShow }: TradesTableProps) {
  const [filter, setFilter] = useState<TradeFilter>({ text: "", outcome: "", reason: "" });
  const [sort, setSort] = useState<Sort>({ key: "entry_date", direction: 1 });
  const [page, setPage] = useState(0);
  const rows = useMemo(() => sortTrades(filterTrades(trades?.items ?? [], filter), sort), [trades, filter, sort]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const at = Math.min(page, pages - 1);

  const change = (part: Partial<TradeFilter>) => {
    setFilter({ ...filter, ...part });
    setPage(0);
  };
  const header = (key: SortKey, title: string) => (
    <th aria-sort={sort.key === key ? (sort.direction === 1 ? "ascending" : "descending") : "none"}>
      <button type="button" class="bt-sort" onClick={() => setSort({ key, direction: sort.key === key && sort.direction === 1 ? -1 : 1 })}>
        {title}
        <span aria-hidden="true">{sort.key === key ? (sort.direction === 1 ? " ▲" : " ▼") : ""}</span>
      </button>
    </th>
  );

  return (
    <section aria-label="交易明細">
      <h3>交易明細</h3>
      <p class="bt-note">
        價格為原始價、已含滑價；損益與報酬已扣手續費與證交稅。持有期間的股利以除息日再投入計，所以賣出股數可能多於買進股數。
      </p>
      {error && <p role="alert">交易明細載入失敗：{error}</p>}
      {!trades && !error && <p>載入交易明細{loaded > 0 && `（已載入 ${count(loaded, "筆")}）`}…</p>}
      {trades?.total === 0 && <p>期間內沒有任何買進。</p>}
      {trades && trades.total > 0 && (
        <>
          {trades.total > trades.items.length && (
            <p class="bt-warn">
              共 {count(trades.total, "筆")}，只載入最早的 {count(MAX_ROWS, "筆")}；篩選與匯出都只含這些，其餘請在上方逐檔查看。
            </p>
          )}
          <div class="bt-toolbar">
            <label>
              標的 <input type="search" value={filter.text} placeholder="代碼或名稱" onInput={(e) => change({ text: e.currentTarget.value })} />
            </label>
            <label>
              結果{" "}
              <select value={filter.outcome} onChange={(e) => change({ outcome: e.currentTarget.value as TradeFilter["outcome"] })}>
                {OUTCOMES.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              出場原因{" "}
              <select value={filter.reason} onChange={(e) => change({ reason: e.currentTarget.value })}>
                <option value="">全部</option>
                {reasons.map(({ reason }) => (
                  <option key={reason} value={reason}>
                    {EXIT_LABELS[reason]}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" disabled={rows.length === 0} onClick={() => saveCsv(fileName, toCsv(tradeRows(rows)))}>
              下載 CSV（{count(rows.length, "筆")}）
            </button>
          </div>
          <div class="bt-scroll bt-scroll-tall">
            <table class="bt-table bt-trades">
              <thead>
                <tr>
                  {header("symbol", "標的")}
                  {header("entry_date", "買進日")}
                  <th>買進價</th>
                  <th>股數</th>
                  {header("exit_date", "賣出日")}
                  <th>賣出價</th>
                  <th>出場原因</th>
                  {header("holding_days", "持有交易日")}
                  {header("net_profit_twd", "損益")}
                  {header("net_return", "報酬率")}
                  <th>K 線</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(at * PAGE, (at + 1) * PAGE).map((trade) => (
                  <tr key={trade.id}>
                    <td>
                      {trade.symbol} {trade.name}
                    </td>
                    <td>{trade.entry_date}</td>
                    <td>{price(trade.entry_price)}</td>
                    <td>{count(trade.entry_shares)}</td>
                    <td>{trade.exit_date ?? "—"}</td>
                    <td>{trade.status === "open" ? `${price(trade.last_price)}（最後收盤）` : price(trade.exit_price)}</td>
                    <td>{exitLabel(trade)}</td>
                    <td>{trade.holding_days}</td>
                    <td class={tone(trade.net_profit_twd)}>{twd(trade.net_profit_twd, true)}</td>
                    <td class={tone(trade.net_return)}>{percent(trade.net_return, true)}</td>
                    <td>
                      <button type="button" aria-label={`在 K 線看 ${trade.symbol} ${trade.entry_date} 的交易`} onClick={() => onShow(trade)}>
                        查看
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && <p>沒有符合條件的交易。</p>}
          {pages > 1 && (
            <div class="bt-toolbar">
              <button type="button" disabled={at === 0} onClick={() => setPage(at - 1)}>
                上一頁
              </button>
              <span>
                第 {at + 1}／{pages} 頁
              </span>
              <button type="button" disabled={at === pages - 1} onClick={() => setPage(at + 1)}>
                下一頁
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
