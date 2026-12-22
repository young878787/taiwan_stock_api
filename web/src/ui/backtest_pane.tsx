/** 回測頁的掛載點：第一次開啟才下載，之後切頁只隱藏，表單與結果都保留。 */
import { useEffect, useState } from "preact/hooks";

import type { Services } from "./services";

type Page = (typeof import("../backtest"))["BacktestPage"];

export function BacktestPane({ services, active }: { services: Services; active: boolean }) {
  const [Page, setPage] = useState<Page | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!active || Page) return;
    setFailed(false);
    import("../backtest").then(
      (module) => setPage(() => module.BacktestPage),
      () => setFailed(true),
    );
  }, [active, Page]);

  return (
    <div class="backtest" hidden={!active}>
      {Page ? (
        <Page
          api={services.api}
          loader={services.backtestLoader}
          theme={services.theme.value}
          initialSymbol={services.chart.requested.peek()}
        />
      ) : (
        <p role={failed ? "alert" : "status"}>{failed ? "回測頁載入失敗，請重新整理" : "載入回測頁…"}</p>
      )}
    </div>
  );
}
