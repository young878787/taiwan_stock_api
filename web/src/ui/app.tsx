/** 版面骨架與全域快捷鍵。回測頁與系統頁蓋在圖表上方，圖表不卸載。 */
import { useEffect, useState } from "preact/hooks";

import { BacktestPane } from "./backtest_pane";
import type { Services } from "./services";
import { keyAction } from "./state/keyboard";
import { StatusBar } from "./system/status_bar";
import { SystemPane } from "./system_pane";
import { DrawingOverlay } from "./drawing/drawing_overlay";
import { DrawingPanel } from "./drawing/drawing_panel";
import { SideRail, TABS, type Tab } from "./rail/side_rail";
import { ToolRail } from "./rail/tool_rail";
import { CONTROL, quickKey } from "./topbar/quick_keys";
import { SEARCH_ID } from "./topbar/search_box";
import { Topbar } from "./topbar/topbar";
import { WatchlistPanel } from "./watchlist/watchlist_panel";
import { ChartArea } from "./workspace/chart_area";
import { IndicatorPanel } from "./workspace/indicator_panel";
import { RangeBar } from "./workspace/range_bar";

/** 手機寬度（同 workspace.css）：側欄是蓋住圖表的抽屜，預設收合。 */
const NARROW = "(max-width: 760px)";

export function App({ services }: { services: Services }) {
  const [tab, setTab] = useState<Tab | null>(() => (window.matchMedia(NARROW).matches ? null : "watchlist"));
  const { chart, drawing, route } = services;
  const page = route.value.page;
  const covered = page !== "chart";

  useEffect(() => services.start(), [services]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const action = keyAction({
        key: event.key,
        code: event.code,
        ctrlKey: event.ctrlKey,
        metaKey: event.metaKey,
        altKey: event.altKey,
        shiftKey: event.shiftKey,
        isComposing: event.isComposing,
        target: event.target as HTMLElement | null,
      });
      if (action === null) {
        const quick = covered ? null : quickKey(event, (event.target as HTMLElement | null)?.closest?.(CONTROL) != null);
        // 不攔預設行為：同一次按鍵的字元會落進剛聚焦的搜尋框
        if (quick === "type") document.getElementById(SEARCH_ID)?.focus();
        else if (quick) {
          event.preventDefault();
          services.stepSymbol(quick === "next" ? 1 : -1);
        }
        return;
      }
      if (action === "search") {
        event.preventDefault();
        if (covered) location.hash = "#/";
        requestAnimationFrame(() => document.getElementById(SEARCH_ID)?.focus());
      } else if (action === "escape") {
        if (covered) location.hash = "#/";
        else if (!drawing.escape() && !chart.escape() && window.matchMedia(NARROW).matches) setTab(null);
      } else if (!covered) {
        if (action === "delete") chart.removeSelected();
        else if (action === "undo") chart.undo();
        else if (action === "redo") chart.redo();
        // 窄螢幕只看不畫
        else if (window.matchMedia(NARROW).matches || !drawing.key(action)) return;
        if (action !== "delete") event.preventDefault();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chart, drawing, covered, services]);

  const name = TABS.find(([id]) => id === tab)?.[1];
  return (
    <div class="app">
      <Topbar services={services} onIndicators={() => setTab("indicators")} />
      <main>
        <div class={tab ? "workspace" : "workspace collapsed"} hidden={covered}>
          <ToolRail services={services} />
          <ChartArea services={services} onIndicators={() => setTab("indicators")} />
          <DrawingOverlay services={services} onIndicators={() => setTab("indicators")} />
          <RangeBar services={services} />
          {tab && (
            <section class="side" role="tabpanel" aria-label={name}>
              {tab === "watchlist" && <WatchlistPanel services={services} />}
              {tab === "indicators" && <IndicatorPanel services={services} />}
              {tab === "drawings" && <DrawingPanel services={services} />}
            </section>
          )}
          <SideRail current={tab} onSelect={setTab} />
        </div>
        <BacktestPane services={services} active={page === "backtest"} />
        {page === "system" && <SystemPane services={services} />}
      </main>
      <StatusBar services={services} />
    </div>
  );
}
