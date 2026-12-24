/** 標的搜尋：點了聚焦（鍵盤用指令面板）、↑↓ 選取、Enter 切換、Esc 收合；沒輸入時列最近看過的。 */
import { Search } from "lucide-preact";
import { useRef, useState } from "preact/hooks";

import { ICON } from "../common/icon_button";
import { Segmented } from "../common/segmented";
import { SymbolLine } from "../common/symbol_line";
import { useSymbolPicker } from "../common/symbol_picker";
import { keyText } from "../drawing/shortcuts";
import { MARKETS } from "../format/labels";
import { chartHash, type Services } from "../services";
import type { SymbolItem } from "../state/symbol_search";

type Scope = "all" | SymbolItem["market"];
const SCOPES: readonly (readonly [Scope, string])[] = [["all", "全部"], ...(Object.entries(MARKETS) as [SymbolItem["market"], string][])];

export function SearchBox({ services }: { services: Services }) {
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<Scope>("all");
  const input = useRef<HTMLInputElement>(null);
  const all = services.symbols.value;
  const requested = services.chart.requested.value;
  const current = all.find((s) => s.symbol === requested);
  const symbols = !open || scope === "all" ? all : all.filter((s) => s.market === scope);
  const recents = open ? services.recents.list.value.flatMap((code) => symbols.find((s) => s.symbol === code && code !== requested) ?? []) : [];

  const choose = (symbol: string) => {
    services.openSymbol(symbol);
    // 系統頁看不到標的，選了就帶去看盤；回測頁由表單接手
    if (services.route.peek().page === "system") location.hash = chartHash(symbol);
    input.current?.blur();
  };
  const picker = useSymbolPicker({
    symbols: open ? symbols : [],
    suggested: recents,
    onPick: (symbol) => choose(symbol),
  });
  const { items, index } = picker;
  const empty = picker.query.trim() === "";

  return (
    <div class="search">
      <Search {...ICON} size={15} />
      <input
        {...picker.input}
        ref={input}
        type="text"
        role="combobox"
        aria-label="搜尋代碼或名稱"
        aria-expanded={open && items.length > 0}
        aria-controls="search-results"
        aria-activedescendant={open && items[index] ? `search-${items[index].symbol}` : undefined}
        placeholder={open || !current ? "代碼或名稱" : `${current.symbol} ${current.name}`}
        title={`搜尋標的（直接打字，或按 ${keyText("Ctrl+K")}）`}
        onFocus={() => setOpen(true)}
        onBlur={() => {
          setOpen(false);
          picker.reset();
        }}
        onKeyDown={(event) => {
          if (!picker.onKey(event) && event.key === "Escape") event.currentTarget.blur();
        }}
      />
      {open && (
        // 點面板內任何地方都不讓輸入框失焦
        <div class="search-panel" onMouseDown={(event) => event.preventDefault()}>
          <Segmented label="市場" options={SCOPES} value={scope} onChange={setScope} />
          {empty && items.length > 0 && <p class="muted">最近看過</p>}
          <ul id="search-results" role="listbox" aria-label="搜尋結果" class="symbol-options">
            {items.map((item, i) => (
              <li
                key={item.symbol}
                id={`search-${item.symbol}`}
                role="option"
                aria-selected={i === index}
                ref={(node) => {
                  if (i === index) node?.scrollIntoView({ block: "nearest" });
                }}
                onClick={() => choose(item.symbol)}
                onMouseMove={() => i !== index && picker.setActive(i)}
              >
                <SymbolLine item={item} />
              </li>
            ))}
          </ul>
          {items.length === 0 && (
            <p class="muted">
              {services.symbolsFailed.value ? "標的清單無法載入" : empty ? "輸入代碼或名稱" : "找不到符合的標的"}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
