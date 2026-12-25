/** 進出場：左側各檔損益，點一檔看它全部的買賣點；點任一筆交易，K 線跳到那一天。 */
import { useEffect, useMemo, useRef, useState } from "preact/hooks";

import type { AdjustView, ChartPort, ThemeName } from "../../chart";
import { describeError, isoToDays, type BacktestResultV2, type BarColumns, type BarsLoader } from "../../data";
import { count, exitLabel, percent, tone, twd, type Trade } from "../format";
import { markersOf, type TradesApi } from "./trades";

export type CreateChart = (options: { theme: ThemeName }) => ChartPort;

/** 去掉回測結束日之後的 K 棒。 */
export function barsUntil(bars: BarColumns, end: string): BarColumns {
  const limit = isoToDays(end);
  let n = bars.n;
  while (n > 0 && (bars.date[n - 1] as number) > limit) n--;
  return {
    n,
    priceScale: bars.priceScale,
    date: bars.date.subarray(0, n),
    open: bars.open.subarray(0, n),
    high: bars.high.subarray(0, n),
    low: bars.low.subarray(0, n),
    close: bars.close.subarray(0, n),
    volumeShares: bars.volumeShares.subarray(0, n),
    turnoverTwd: bars.turnoverTwd.subarray(0, n),
  };
}

/** 清單一次列出的檔數上限；其餘用搜尋找。 */
const LISTED = 300;

/** 正在看哪一檔、跳到哪一天；同一天再點一次也要跳，所以每次都是新物件。 */
export interface Focus {
  symbol: string;
  date: string | null;
}

interface SymbolListProps {
  symbols: BacktestResultV2["symbols"];
  selected: string;
  onSelect(symbol: string): void;
}

function SymbolList({ symbols, selected, onSelect }: SymbolListProps) {
  const [text, setText] = useState("");
  const [reversed, setReversed] = useState(false);
  const rows = useMemo(() => {
    const wanted = text.trim().toUpperCase();
    const found = symbols.filter((s) => !wanted || s.symbol.startsWith(wanted) || s.name.toUpperCase().includes(wanted));
    return reversed ? found.reverse() : found;
  }, [symbols, text, reversed]);
  return (
    <div class="bt-symbols">
      <div class="bt-toolbar">
        <input type="search" value={text} placeholder="代碼或名稱" aria-label="搜尋標的" onInput={(e) => setText(e.currentTarget.value)} />
        <button type="button" onClick={() => setReversed(!reversed)}>
          {reversed ? "虧損在前" : "獲利在前"}
        </button>
      </div>
      <ul aria-label="各檔損益">
        {rows.slice(0, LISTED).map((item) => (
          <li key={item.symbol}>
            <button type="button" aria-pressed={item.symbol === selected} onClick={() => onSelect(item.symbol)}>
              <span>
                {item.symbol} {item.name}
              </span>
              <span class={tone(item.net_profit_twd)}>{twd(item.net_profit_twd, true)}</span>
              <span class="bt-note">
                {count(item.closed_trades, "筆")}
                {item.win_rate !== null && `｜勝率 ${percent(item.win_rate, false, 0)}`}
                {item.open && "｜持倉中"}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {rows.length > LISTED && (
        <p class="bt-note">
          共 {count(rows.length, "檔")}，列出前 {LISTED} 檔；其餘請搜尋。
        </p>
      )}
    </div>
  );
}

export interface TradeChartProps {
  api: TradesApi;
  jobId: string;
  result: BacktestResultV2;
  focus: Focus;
  onFocus(focus: Focus): void;
  loader: BarsLoader;
  createChart: CreateChart;
  theme: ThemeName;
}

export function TradeChart({ api, jobId, result, focus, onFocus, loader, createChart, theme }: TradeChartProps) {
  const container = useRef<HTMLDivElement>(null);
  const port = useRef<ChartPort | null>(null);
  /** K 線分兩段載入，前一段可能還不含要跳的日期；每次換資料都再跳一次。 */
  const target = useRef<string | null>(null);
  const [adjust, setAdjust] = useState<AdjustView>("none");
  const [trades, setTrades] = useState<Trade[]>([]);
  const [error, setError] = useState("");
  const { symbol } = focus;
  const { end } = result.period;

  useEffect(() => {
    const chart = createChart({ theme });
    port.current = chart;
    const element = container.current as HTMLDivElement;
    chart.mount(element);
    // 切到別頁時本頁只是隱藏（寬度 0），回來才重排；結果也可能在隱藏時才完成
    const observer = new ResizeObserver(([entry]) => {
      if (entry && entry.contentRect.width > 0) chart.resize();
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
      loader.cancel();
      chart.unmount();
      port.current = null;
    };
  }, [loader, createChart]);

  useEffect(() => port.current?.setTheme(theme), [theme]);

  useEffect(() => {
    const controller = new AbortController();
    const fail = (what: string) => (reason: unknown) => controller.signal.aborted || setError(`${what}載入失敗：${describeError(reason)}`);
    let found: Trade[] = [];
    setTrades([]);
    setError("");
    loader
      .load(symbol, (event) => {
        const chart = port.current;
        if (event.type === "meta" || !chart || controller.signal.aborted) return;
        chart.setSeries(barsUntil(event.bars, end), event.meta);
        chart.setMarkers(markersOf(found));
        if (target.current) chart.goToDate(target.current);
      })
      .catch(fail("K 線"));
    api.getBacktestTrades(jobId, { symbol, limit: 5000 }, controller.signal).then(
      (page) => {
        found = page.items;
        setTrades(found);
        port.current?.setMarkers(markersOf(found));
        // 沒有指定日期就看最近一筆
        const latest = found.at(-1);
        target.current ??= latest?.exit_date ?? latest?.entry_date ?? null;
        if (target.current) port.current?.goToDate(target.current);
      },
      fail("交易"),
    );
    return () => controller.abort();
  }, [api, jobId, symbol, end, loader]);

  // 宣告在載入之後：換標的時先清掉舊的目標日，再由載入完成的回呼跳過去
  useEffect(() => {
    target.current = focus.date;
    if (focus.date) port.current?.goToDate(focus.date);
  }, [focus]);

  const change = (next: AdjustView) => {
    port.current?.setAdjust(next);
    setAdjust(next);
  };
  const jump = (date: string) => (
    <button type="button" onClick={() => onFocus({ symbol, date })}>
      {date}
    </button>
  );
  const name = result.symbols.find((s) => s.symbol === symbol)?.name ?? "";

  return (
    <section aria-label="進出場">
      <h3>進出場</h3>
      <div class="bt-inspect">
        <SymbolList symbols={result.symbols} selected={symbol} onSelect={(next) => onFocus({ symbol: next, date: null })} />
        <div class="bt-inspect-main">
          <div class="bt-toolbar">
            <b>
              {symbol} {name}
            </b>
            <label>
              價格{" "}
              <select value={adjust} onChange={(e) => change(e.currentTarget.value as AdjustView)}>
                <option value="none">原始價</option>
                <option value="forward">前復權</option>
              </select>
            </label>
            <span class="bt-note">放大 K 線就會顯示成交價、報酬與出場原因；價格一律是原始成交價。</span>
          </div>
          {error && <p role="alert">{error}</p>}
          <div class="bt-kline" ref={container} />
          <div class="bt-scroll bt-scroll-short">
            <table class="bt-table" aria-label={`${symbol} 的交易`}>
              <thead>
                <tr>
                  <th>買進</th>
                  <th>賣出</th>
                  <th>損益</th>
                  <th>報酬率</th>
                  <th>出場原因</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((trade) => (
                  <tr key={trade.id}>
                    <td>{jump(trade.entry_date)}</td>
                    <td>{trade.exit_date ? jump(trade.exit_date) : "—"}</td>
                    <td class={tone(trade.net_profit_twd)}>{twd(trade.net_profit_twd, true)}</td>
                    <td class={tone(trade.net_return)}>{percent(trade.net_return, true)}</td>
                    <td>{exitLabel(trade)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
  );
}
