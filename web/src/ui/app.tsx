/** 版面骨架與全域快捷鍵。系統頁蓋在圖表上方，圖表不卸載。 */
import { useEffect, useState } from "preact/hooks";

import type { Services } from "./services";
import { isTyping, keyAction } from "./state/keyboard";
import { StatusBar } from "./system/status_bar";
import { SystemPage } from "./system/system_page";
import { ChartArea } from "./workspace/chart_area";
import { ChartBar } from "./workspace/chart_bar";
import { DrawingPanel } from "./workspace/drawing_panel";
import { IndicatorPanel } from "./workspace/indicator_panel";
import { QuoteHeader } from "./workspace/quote_header";
import { SEARCH_ID, SearchBox } from "./workspace/search_box";
import { ToolRail } from "./workspace/tool_rail";
import { WatchlistPanel } from "./workspace/watchlist_panel";

const TABS = [
  ["watchlist", "自選"],
  ["indicators", "指標"],
  ["drawings", "線條"],
] as const;
type Tab = (typeof TABS)[number][0];

export function App({ services }: { services: Services }) {
  const [tab, setTab] = useState<Tab>("watchlist");
  /** 窄螢幕的側欄抽屜；寬螢幕一直顯示。 */
  const [drawer, setDrawer] = useState(false);
  const { chart, route } = services;
  const system = route.value.page === "system";

  useEffect(() => services.start(), [services]);

  // 在圖上點選線條時把屬性面板帶出來
  const selected = chart.selected.value;
  useEffect(() => {
    if (selected !== null) setTab("drawings");
  }, [selected]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const action = keyAction({
        key: event.key,
        ctrlKey: event.ctrlKey,
        metaKey: event.metaKey,
        altKey: event.altKey,
        isComposing: event.isComposing,
        target: event.target as HTMLElement | null,
      });
      // 勾選框之類的焦點上按 Esc 仍可關面板
      if (action === null) {
        if (event.key === "Escape" && !isTyping(event.target as HTMLElement | null)) setDrawer(false);
        return;
      }
      if (action === "search") {
        event.preventDefault();
        if (system) location.hash = "#/";
        requestAnimationFrame(() => document.getElementById(SEARCH_ID)?.focus());
      } else if (action === "escape") {
        if (system) location.hash = "#/";
        else if (!chart.escape()) setDrawer(false);
      } else if (!system) chart.removeSelected();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chart, system]);

  const openTab = (next: Tab) => {
    setDrawer(!(drawer && tab === next));
    setTab(next);
  };

  return (
    <div class="app">
      <header class="top">
        <a class="brand" href="#/">
          kstock
        </a>
        <SearchBox services={services} />
        <QuoteHeader services={services} />
        <nav aria-label="頁面">
          <a href="#/" aria-current={system ? undefined : "page"}>
            看盤
          </a>
          <a href="#/system" aria-current={system ? "page" : undefined}>
            系統
          </a>
          <button type="button" aria-label="切換深淺色主題" onClick={() => services.toggleTheme()}>
            {services.theme.value === "dark" ? "淺色" : "深色"}
          </button>
        </nav>
      </header>
      <main>
        <div class="workspace" hidden={system}>
          <div class="chart-bar">
            <ChartBar services={services} />
            <div class="drawer-buttons">
              {TABS.map(([id, text]) => (
                <button key={id} type="button" aria-expanded={drawer && tab === id} onClick={() => openTab(id)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
          <ToolRail services={services} />
          <ChartArea services={services} />
          <aside class={drawer ? "side open" : "side"} aria-label="側欄">
            <div class="tabs" role="tablist">
              {TABS.map(([id, text]) => (
                <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>
                  {text}
                </button>
              ))}
            </div>
            <div class="tab-body" role="tabpanel">
              {tab === "watchlist" && <WatchlistPanel services={services} />}
              {tab === "indicators" && <IndicatorPanel services={services} />}
              {tab === "drawings" && <DrawingPanel services={services} />}
            </div>
          </aside>
        </div>
        {system && <SystemPage services={services} />}
      </main>
      <StatusBar services={services} />
    </div>
  );
}
