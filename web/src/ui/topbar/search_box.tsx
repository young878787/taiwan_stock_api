/** 標的搜尋：`/` 聚焦、↑↓ 選取、Enter 切換、Esc 收合。 */
import { Search } from "lucide-preact";
import { useState } from "preact/hooks";

import { ICON } from "../common/icon_button";
import { MARKETS } from "../format/labels";
import type { Services } from "../services";
import { searchSymbols } from "../state/symbol_search";

export const SEARCH_ID = "symbol-search";

export function SearchBox({ services }: { services: Services }) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [open, setOpen] = useState(false);
  const [focused, setFocused] = useState(false);
  const current = services.symbols.value.find((s) => s.symbol === services.chart.requested.value);
  const matches = open ? searchSymbols(services.symbols.value, query) : [];
  const index = Math.min(active, matches.length - 1);

  const pick = (symbol: string, input: HTMLInputElement | null) => {
    services.openSymbol(symbol);
    setQuery("");
    setOpen(false);
    input?.blur();
  };

  const onKeyDown = (event: KeyboardEvent) => {
    // 中文輸入法組字中的 Enter、方向鍵屬於輸入法
    if (event.isComposing) return;
    const input = event.currentTarget as HTMLInputElement;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      if (matches.length > 0) setActive((index + step + matches.length) % matches.length);
    } else if (event.key === "Enter") {
      const found = matches[index];
      if (found) pick(found.symbol, input);
    } else if (event.key === "Escape") {
      setQuery("");
      setOpen(false);
      input.blur();
    }
  };

  return (
    <div class="search">
      <Search {...ICON} size={15} />
      <input
        id={SEARCH_ID}
        type="text"
        role="combobox"
        aria-label="搜尋代碼或名稱"
        aria-expanded={matches.length > 0}
        aria-controls="search-results"
        aria-activedescendant={matches[index] ? `search-${matches[index].symbol}` : undefined}
        aria-autocomplete="list"
        autocomplete="off"
        spellcheck={false}
        placeholder={focused || !current ? "代碼或名稱" : `${current.symbol} ${current.name}`}
        title="搜尋標的（按 / ）"
        value={query}
        onInput={(e) => {
          setQuery(e.currentTarget.value);
          setActive(0);
          setOpen(true);
        }}
        onFocus={() => {
          setOpen(true);
          setFocused(true);
        }}
        onBlur={() => {
          setOpen(false);
          setFocused(false);
        }}
        onKeyDown={onKeyDown}
      />
      {open && query.trim() !== "" && (
        <ul id="search-results" role="listbox" class="search-results">
          {matches.map((item, i) => (
            <li
              key={item.symbol}
              id={`search-${item.symbol}`}
              role="option"
              aria-selected={i === index}
              // mousedown 先於輸入框的 blur
              onMouseDown={(e) => {
                e.preventDefault();
                pick(item.symbol, document.getElementById(SEARCH_ID) as HTMLInputElement | null);
              }}
              onMouseEnter={() => setActive(i)}
            >
              <span class="code">{item.symbol}</span>
              <span>{item.name}</span>
              <span class="muted">
                {MARKETS[item.market]}
                {item.status === "delisted" && "・已下市"}
              </span>
            </li>
          ))}
          {matches.length === 0 && (
            <li class="muted">{services.symbolsFailed.value ? "標的清單無法載入" : "找不到符合的標的"}</li>
          )}
        </ul>
      )}
    </div>
  );
}
