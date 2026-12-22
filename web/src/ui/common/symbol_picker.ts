/** 標的輸入框共用的行為：結果、↑↓／Enter、輸入法組字。頂欄搜尋與清單的「＋」都用它。 */
import { useRef, useState } from "preact/hooks";

import { searchSymbols, type SymbolItem } from "../state/symbol_search";

interface Options {
  symbols: readonly SymbolItem[];
  /** 沒有輸入時列出的標的。 */
  suggested: readonly SymbolItem[];
  onPick: (symbol: string) => void;
}

export function useSymbolPicker({ symbols, suggested, onPick }: Options) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const composing = useRef(false);
  const shown = useRef<readonly SymbolItem[]>([]);

  let items: readonly SymbolItem[] = query.trim() === "" ? suggested : searchSymbols(symbols, query, 50);
  // 注音組字到一半一定找不到：先留著上一批結果，不閃「找不到」
  if (items.length === 0 && composing.current) items = shown.current;
  shown.current = items;
  const index = Math.min(active, items.length - 1);

  const change = (next: string) => {
    setQuery(next);
    setActive(0);
  };

  return {
    query,
    items,
    index,
    setActive,
    /** 收合時呼叫。 */
    reset: () => change(""),
    input: {
      value: query,
      autocomplete: "off",
      spellcheck: false,
      "aria-autocomplete": "list" as const,
      onInput: (event: { currentTarget: HTMLInputElement }) => change(event.currentTarget.value),
      onCompositionStart: () => (composing.current = true),
      onCompositionEnd: (event: { currentTarget: HTMLInputElement }) => {
        composing.current = false;
        change(event.currentTarget.value);
      },
    },
    /** 有處理回傳 true。組字中的 Enter、方向鍵屬於輸入法。 */
    onKey(event: KeyboardEvent): boolean {
      if (event.isComposing || event.key === "Process") return true;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        if (items.length > 0) setActive((index + step + items.length) % items.length);
        return true;
      }
      if (event.key === "Enter") {
        const found = items[index];
        if (found) onPick(found.symbol);
        return true;
      }
      return false;
    },
  };
}
