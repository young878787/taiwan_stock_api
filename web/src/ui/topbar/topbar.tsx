/** 頂欄：標的、週期、圖型、指標、比較、復原／重做、版面、匯出、全螢幕、主題、換頁。 */
import {
  AreaChart,
  CandlestickChart,
  ChevronDown,
  GitCompareArrows,
  LayoutGrid,
  Maximize,
  Moon,
  Redo2,
  SlidersHorizontal,
  Sun,
  Undo2,
} from "lucide-preact";

import type { Layout } from "../../data";
import { ICON, IconButton } from "../common/icon_button";
import { NamedMenu } from "../common/named_menu";
import { MenuItem, Popover } from "../common/popover";
import { Segmented } from "../common/segmented";
import { INTERVALS } from "../format/labels";
import type { Services } from "../services";
import { ReplayButton } from "../replay/replay_bar";
import { ExportMenu, MoreMenu } from "../shell/export_menu";
import { newLayout } from "../state/defaults";
import { CHART_TYPES, toggleFullscreen } from "./actions";
import { SearchBox } from "./search_box";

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

/** 除權息事件表還沒入庫：圖上沒有標記不代表這檔沒有除權息。 */
function eventsMissing(services: Services): boolean {
  const state = services.status.value;
  return state.kind === "ok" && !state.status.tables.some(({ table, last_date }) => table === "adj_event" && last_date);
}

function ChartControls({ services, onIndicators }: { services: Services; onIndicators: () => void }) {
  const { chart, layouts } = services;
  const layout = layouts.current.value;
  const patch = (changes: Partial<Layout>) => services.patchLayout(changes);
  const type = layout?.chart_type ?? "candle";
  const marks = layout?.marks?.ex_dividend ?? true;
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
        <hr />
        <MenuItem checked={marks} onSelect={() => patch({ marks: { ...layout?.marks, ex_dividend: !marks } })}>
          顯示除權息標記
        </MenuItem>
        {eventsMissing(services) && <p class="shell-menu-note">除權息資料尚未入庫</p>}
      </Popover>
      <button type="button" class="text-button" aria-label="新增指標" title="指標（/）" onClick={onIndicators}>
        <SlidersHorizontal {...ICON} />
        指標
      </button>
      <button type="button" class="text-button desktop" title="和其他標的比較漲跌幅" onClick={() => (services.dialog.value = { kind: "compare" })}>
        <GitCompareArrows {...ICON} />
        比較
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
      <span class="desktop">
        <ExportMenu services={services} />
      </span>
      <span class="shell-mobile">
        <MoreMenu services={services} />
      </span>
      <IconButton label="全螢幕" class="desktop" onClick={() => void toggleFullscreen()}>
        <Maximize {...ICON} />
      </IconButton>
    </>
  );
}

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
