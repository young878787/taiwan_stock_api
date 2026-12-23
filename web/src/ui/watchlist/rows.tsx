/** 清單的列：標題列排序、分組、每檔一列。行情晚於 asOf 時顯示「—」。 */
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, GripVertical, MoreHorizontal, X } from "lucide-preact";
import { useState } from "preact/hooks";

import { ICON } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import { SymbolIcon } from "../common/symbol_line";
import { directionOf, formatPercent, formatPrice, formatSigned, formatVolume } from "../format/quote";
import type { ListedQuote } from "../live/today";
import type { Services } from "../services";
import type { SymbolItem } from "../state/symbol_search";
import { nextSort, visibleQuote, type SortKey } from "./arrange";
import { collapseSection, moveSection, remove, removeSection, renameSection, type Group } from "./edit";
import { NameForm } from "./name_form";

const SMALL = { ...ICON, size: 14 };

const COLUMNS: readonly (readonly [SortKey, string])[] = [
  ["symbol", "標的"],
  ["close", "收盤"],
  ["change", "漲跌"],
  ["change_pct", "漲跌幅"],
  ["volume_shares", "量（張）"],
];

export function ColumnHeads({ services }: { services: Services }) {
  const { sort, volume } = services.watchPrefs.value.value;
  return (
    <div class="watch-columns" role="group" aria-label="排序">
      {COLUMNS.filter(([key]) => volume || key !== "volume_shares").map(([key, name]) => {
        const active = sort?.key === key ? sort : null;
        const state = active ? (active.descending ? "，由大到小" : "，由小到大") : "";
        return (
          <button
            key={key}
            type="button"
            aria-label={`依${name}排序${state}`}
            data-sort={active ? (active.descending ? "descending" : "ascending") : "none"}
            title="再點一次反向，第三次回到自訂順序"
            onClick={() => services.watchPrefs.set({ sort: nextSort(sort, key) })}
          >
            {name}
            {active && (active.descending ? <ArrowDown {...SMALL} size={11} /> : <ArrowUp {...SMALL} size={11} />)}
          </button>
        );
      })}
    </div>
  );
}

export function SectionHead({ services, group, count }: { services: Services; group: Group & { id: string }; count: number }) {
  const { watchlists } = services;
  const [renaming, setRenaming] = useState(false);
  const { id, name, collapsed } = group;
  if (renaming) {
    return <NameForm label="分組名稱" initial={name} onSubmit={(next) => watchlists.update(renameSection(id, next))} onClose={() => setRenaming(false)} />;
  }
  return (
    <div class="section-head" data-drop="" data-section={id}>
      <button type="button" class="section-toggle" aria-expanded={!collapsed} onClick={() => watchlists.update(collapseSection(id, !collapsed))}>
        {collapsed ? <ChevronRight {...SMALL} /> : <ChevronDown {...SMALL} />}
        <span>{name}</span>
        <span class="muted">{count}</span>
      </button>
      <Popover label={`分組「${name}」選單`} align="end" trigger={<MoreHorizontal {...SMALL} />}>
        <MenuItem onSelect={() => setRenaming(true)}>分組改名</MenuItem>
        <MenuItem onSelect={() => watchlists.update(moveSection(id, -1))}>往上移</MenuItem>
        <MenuItem onSelect={() => watchlists.update(moveSection(id, 1))}>往下移</MenuItem>
        <MenuItem hint="保留標的" onSelect={() => watchlists.update(removeSection(id))}>
          刪除分組
        </MenuItem>
      </Popover>
    </div>
  );
}

/** 升降單位表同後端 serving/category.py：受益證券的類別是股票，但用 ETF 的二級制。 */
const tickRule = (item: SymbolItem | undefined) =>
  item === undefined || (item.category === "stock" && item.industry !== "受益證券") ? "stock" : "etf";

function Cells({ quote, item, volume }: { quote: ListedQuote | null; item: SymbolItem | undefined; volume: boolean }) {
  const rule = tickRule(item);
  const date = quote?.date ?? "";
  const tone = directionOf(quote?.change ?? null);
  return (
    <>
      <span class="num">{formatPrice(quote?.close ?? null, rule, date)}</span>
      <span class={`num ${tone}`}>{formatSigned(quote?.change ?? null, rule, date, [quote?.close ?? null, quote?.base ?? null])}</span>
      <span class={`num ${tone}`}>{formatPercent(quote?.change_pct ?? null)}</span>
      {volume && <span class="num muted">{formatVolume(quote?.volume_shares ?? null).replace(" 張", "")}</span>}
    </>
  );
}

interface RowProps {
  services: Services;
  symbol: string;
  item: SymbolItem | undefined;
  quote: ListedQuote | undefined;
  /** 清單裡多數標的的最後日期；較舊的標示自己的日期。 */
  latest: string;
  asOf: string | null;
  section: string | null;
  dragging: boolean;
  onPointerDown: (event: PointerEvent) => void;
}

export function Row({ services, symbol, item, quote: raw, latest, asOf, section, dragging, onPointerDown }: RowProps) {
  const quote = visibleQuote(raw, asOf);
  const current = services.chart.requested.value === symbol;
  const stale = quote !== null && quote.date < latest;
  const notes = [quote && (quote.liveAt ? `${quote.date} 盤中 ${quote.liveAt}` : `${quote.date} 收盤`), quote?.ex_dividend && "漲跌以除權息參考價計", quote?.provisional && "成交量為暫值"].filter(Boolean);
  return (
    <li data-symbol={symbol} data-drop={symbol} data-section={section ?? ""} class={dragging ? "dragging" : undefined} onPointerDown={onPointerDown}>
      <span class="row-grip" aria-hidden="true">
        <GripVertical {...SMALL} />
      </span>
      <button type="button" class="row-main" aria-current={current} title={notes.join("；")} onClick={() => services.openSymbol(symbol)}>
        <SymbolIcon symbol={symbol} name={item?.name ?? ""} />
        <span class="symbol-text">
          <span>
            <span class="code">{symbol}</span>
            {quote?.ex_dividend && <span class="ex">除</span>}
          </span>
          <span class="muted">{stale ? `${quote.date} 止` : (item?.name ?? "")}</span>
        </span>
        <Cells quote={quote} item={item} volume={services.watchPrefs.value.value.volume} />
      </button>
      <button
        type="button"
        class="row-remove"
        aria-label={`移除 ${symbol}`}
        title="從清單移除"
        onPointerDown={(event) => event.stopPropagation()}
        onClick={() => services.watchlists.update(remove(symbol))}
      >
        <X {...SMALL} />
      </button>
    </li>
  );
}
