/**
 * 回測示範頁（`backtest-demo.html`）：E2E 與手動檢查用，不在正式建置內。
 * `window.__backtest` 供 E2E 讀取 K 線上的標記。
 */
import { render } from "preact";

import { createChartPort, type ChartPort, type ThemeName } from "../chart";
import { createApiClient, createBarsLoader, createIdbCache } from "../data";
import { BacktestPage } from "./index";

declare global {
  interface Window {
    __backtest: { port: ChartPort | null };
  }
}

const params = new URLSearchParams(location.search);
const api = createApiClient();
const loader = createBarsLoader({ api, cache: createIdbCache() });
window.__backtest = { port: null };
const createChart = (options: { theme: ThemeName }) => (window.__backtest.port = createChartPort(options));

const root = document.getElementById("app");
if (root) {
  render(
    <BacktestPage
      api={api}
      loader={loader}
      createChart={createChart}
      theme={(params.get("theme") as ThemeName | null) ?? "light"}
      initialSymbol={params.get("symbol") ?? ""}
      pollMs={Number(params.get("poll") ?? 700)}
    />,
    root,
  );
}
