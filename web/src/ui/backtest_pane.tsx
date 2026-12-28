/** 回測頁的掛載點：第一次開啟才下載，之後切頁只隱藏，表單與結果都保留。 */
import { useEffect, useState } from "preact/hooks";

import type { Services } from "./services";
import { rangeStart } from "./state/ranges";

/** 預設期間：到最後交易日為止的近幾年。 */
const YEARS = 5;

type Page = (typeof import("../backtest"))["BacktestPage"];

export function BacktestPane({ services, active }: { services: Services; active: boolean }) {
  const [Page, setPage] = useState<Page | null>(null);
  const [failed, setFailed] = useState(false);
  const status = services.status.value;
  const last = status.kind === "ok" ? status.status.tables.find(({ table }) => table === "daily")?.last_date : null;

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
          active={active}
          loader={services.backtestLoader}
          theme={services.theme.value}
          symbol={services.chart.requested.value}
          {...(last && { start: rangeStart(last, YEARS * 12), end: last })}
        />
      ) : (
        <p role={failed ? "alert" : "status"}>{failed ? "回測頁載入失敗，請重新整理" : "載入回測頁…"}</p>
      )}
    </div>
  );
}
