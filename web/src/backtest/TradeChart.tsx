/** K 線與進出場標記；只顯示到回測結束日，讓最後的進出點落在畫面內。 */
import { useEffect, useRef, useState } from "preact/hooks";

import type { AdjustView, ChartMarker, ChartPort, ThemeName } from "../chart";
import { isoToDays, type BacktestResult, type BarColumns, type BarsLoader } from "../data";

export type CreateChart = (options: { theme: ThemeName }) => ChartPort;

export function markersOf(trades: BacktestResult["trades"]): ChartMarker[] {
  return trades.flatMap((trade): ChartMarker[] => [
    { date: trade.entry_date, kind: "entry", priceRaw: trade.entry_price_raw },
    // 持倉中的部位沒有出場點
    ...(trade.exit_date !== null && trade.exit_price_raw !== null
      ? [{ date: trade.exit_date, kind: "exit" as const, priceRaw: trade.exit_price_raw }]
      : []),
  ]);
}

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

export interface TradeChartProps {
  result: BacktestResult;
  loader: BarsLoader;
  createChart: CreateChart;
  theme: ThemeName;
}

export function TradeChart({ result, loader, createChart, theme }: TradeChartProps) {
  const container = useRef<HTMLDivElement>(null);
  const port = useRef<ChartPort | null>(null);
  const [adjust, setAdjust] = useState<AdjustView>("none");
  const [error, setError] = useState("");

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
    setError("");
    setAdjust("none");
    void loader
      .load(result.symbol, (event) => {
        if (event.type === "meta") return;
        chart.setSeries(barsUntil(event.bars, result.period.end), event.meta);
        chart.setMarkers(markersOf(result.trades));
      })
      .catch((reason: unknown) => setError(`K 線載入失敗：${reason instanceof Error ? reason.message : String(reason)}`));
    return () => {
      observer.disconnect();
      loader.cancel();
      chart.unmount();
      port.current = null;
    };
  }, [result, loader, createChart]);

  useEffect(() => port.current?.setTheme(theme), [theme]);

  const change = (next: AdjustView) => {
    port.current?.setAdjust(next);
    setAdjust(next);
  };

  return (
    <section aria-label="K 線進出場">
      <h3>K 線進出場（日 K）</h3>
      <div class="bt-toolbar">
        <label>
          價格
          <select value={adjust} onChange={(e) => change(e.currentTarget.value as AdjustView)}>
            <option value="none">原始價</option>
            <option value="forward">前復權</option>
          </select>
        </label>
        <span class="bt-note">「買」標在成交日 K 棒下方、「賣」標在上方（成交價見交易明細）；可拖曳查看更早的進出點。</span>
      </div>
      {error && <p role="alert">{error}</p>}
      <div class="bt-kline" ref={container} />
    </section>
  );
}
