/** 頂欄：標的、週期、圖型、指標、復原／重做、版面、截圖、全螢幕、主題、換頁。 */
import {
  AreaChart,
  Camera,
  CandlestickChart,
  ChevronDown,
  LayoutGrid,
  Maximize,
  Moon,
  Redo2,
  SlidersHorizontal,
  Sun,
  Undo2,
} from "lucide-preact";

import type { ChartType } from "../../chart";
import type { Layout } from "../../data";
import { ICON, IconButton } from "../common/icon_button";
import { NamedMenu } from "../common/named_menu";
import { MenuItem, Popover } from "../common/popover";
import { Segmented } from "../common/segmented";
import { INTERVALS } from "../format/labels";
import type { Services } from "../services";
import { ReplayButton } from "../replay/replay_bar";
import { newLayout } from "../state/defaults";
import { SearchBox } from "./search_box";

const CHART_TYPES: readonly (readonly [ChartType, string])[] = [
  ["candle", "實心 K 棒"],
  ["hollow", "空心 K 棒（上漲空心）"],
  ["ohlc", "美國線"],
  ["area", "收盤面積圖"],
];

const PAGES = [
  ["chart", "#/", "看盤"],
  ["backtest", "#/backtest", "回測"],
  ["system", "#/system", "系統"],
] as const;

function LayoutMenu({ services }: { services: Services }) {
  const { layouts } = services;
  const layout = layouts.current.value;
  return (
    <Popover
      label="版面"
      triggerClass="text-button"
      align="end"
      keepOpen
      trigger={
        <>
          <LayoutGrid {...ICON} />
          <span class="layout-name">{layout?.name ?? "版面"}</span>
          <ChevronDown {...ICON} size={14} />
        </>
      }
    >
      <NamedMenu
        kind="版面"
        items={layouts.items.value}
        selectedId={layouts.selectedId.value}
        canRemove={layouts.items.value.length > 1}
        onSelect={layouts.select}
        onCreate={(name) => layouts.create(newLayout(name, layout ?? undefined))}
        onRename={(name) => services.patchLayout({ name })}
        onRemove={(id) => void layouts.remove(id)}
      />
    </Popover>
  );
}

function ChartControls({ services, onIndicators }: { services: Services; onIndicators: () => void }) {
  const { chart, layouts } = services;
  const layout = layouts.current.value;
  const patch = (changes: Partial<Layout>) => services.patchLayout(changes);
  const type = layout?.chart_type ?? "candle";
  const { undo, redo } = chart.history.value;
  return (
    <>
      <Segmented label="週期" options={INTERVALS} value={layout?.interval} onChange={(interval) => patch({ interval })} />
      <Popover label="圖型" trigger={type === "area" ? <AreaChart {...ICON} /> : <CandlestickChart {...ICON} />}>
        {CHART_TYPES.map(([value, name]) => (
          <MenuItem key={value} checked={value === type} onSelect={() => patch({ chart_type: value })}>
            {name}
          </MenuItem>
        ))}
      </Popover>
      <button type="button" class="text-button" onClick={onIndicators}>
        <SlidersHorizontal {...ICON} />
        設定指標
      </button>
      <ReplayButton services={services} />
      <span class="divider desktop" />
      <IconButton label="復原" hint="復原（Ctrl+Z）" class="desktop" disabled={undo === 0} onClick={() => chart.undo()}>
        <Undo2 {...ICON} />
      </IconButton>
      <IconButton label="重做" hint="重做（Ctrl+Shift+Z）" class="desktop" disabled={redo === 0} onClick={() => chart.redo()}>
        <Redo2 {...ICON} />
      </IconButton>
      {layouts.state.value === "offline" && <span class="badge warn">版面未載入，變更不會儲存</span>}
      <span class="spacer" />
      <LayoutMenu services={services} />
      <IconButton label="截圖" hint="下載目前畫面（PNG）" class="desktop" onClick={() => void services.saveSnapshot()}>
        <Camera {...ICON} />
      </IconButton>
      <IconButton label="全螢幕" class="desktop" onClick={() => void toggleFullscreen()}>
        <Maximize {...ICON} />
      </IconButton>
    </>
  );
}

const toggleFullscreen = () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen());

export function Topbar({ services, onIndicators }: { services: Services; onIndicators: () => void }) {
  const page = services.route.value.page;
  const dark = services.theme.value === "dark";
  return (
    <header class="topbar">
      <a class="brand" href="#/">
        kstock
      </a>
      <SearchBox services={services} />
      <div class="chart-controls" hidden={page !== "chart"}>
        <ChartControls services={services} onIndicators={onIndicators} />
      </div>
      <div class="global-controls">
        <IconButton label="切換深淺色主題" onClick={() => services.toggleTheme()}>
          {dark ? <Sun {...ICON} /> : <Moon {...ICON} />}
        </IconButton>
        <nav aria-label="頁面" class="segmented">
          {PAGES.map(([id, href, name]) => (
            <a key={id} href={href} aria-current={page === id ? "page" : undefined}>
              {name}
            </a>
          ))}
        </nav>
      </div>
    </header>
  );
}
