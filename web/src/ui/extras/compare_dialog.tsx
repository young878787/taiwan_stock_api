/** 新增比較標的：上方是已加入的，下方搜尋；加入後留在原地可接著加下一檔。 */
import { Check, Plus, X } from "lucide-preact";
import type { FunctionComponent } from "preact";
import { useEffect, useRef } from "preact/hooks";

import { Dialog } from "../common/dialog";
import { ICON, IconButton } from "../common/icon_button";
import { SymbolLine } from "../common/symbol_line";
import { useSymbolPicker } from "../common/symbol_picker";
import type { Services } from "../services";
import { MAX_COMPARE } from "./edits";

export const CompareDialog: FunctionComponent<{ services: Services; onClose: () => void }> = ({ services, onClose }) => {
  const { extras, chart, recents, watchlists, layouts } = services;
  const input = useRef<HTMLInputElement>(null);
  const main = chart.requested.value;
  const symbols = services.symbols.value.filter((s) => s.symbol !== main);
  const items = layouts.current.value?.compare ?? [];
  const full = items.length >= MAX_COMPARE;
  const suggested = new Set([...recents.list.value, ...(watchlists.current.value?.symbols ?? [])]);

  const add = (symbol: string) => {
    extras.addCompare(symbol);
    input.current?.focus();
    input.current?.select();
  };
  const picker = useSymbolPicker({
    symbols,
    suggested: [...suggested].flatMap((code) => symbols.find((s) => s.symbol === code) ?? []).slice(0, 8),
    onPick: add,
  });
  useEffect(() => input.current?.focus(), []);

  return (
    <Dialog title="比較" class="ext-compare" onClose={onClose}>
      {items.length > 0 && (
        <ul class="ext-chosen" aria-label="比較中的標的">
          {items.map(({ symbol, color }) => (
            <li key={symbol}>
              <span class="ext-dot" style={{ background: color }} />
              <span class="code">{symbol}</span>
              {services.symbols.value.find((s) => s.symbol === symbol)?.name}
              <IconButton label={`移除比較 ${symbol}`} onClick={() => extras.removeCompare(symbol)}>
                <X {...ICON} size={14} />
              </IconButton>
            </li>
          ))}
        </ul>
      )}
      <input {...picker.input} ref={input} type="text" aria-label="要比較的標的" placeholder="代碼或名稱" onKeyDown={picker.onKey} />
      <p class="muted" role="status">
        {full ? `最多比較 ${MAX_COMPARE} 檔` : "以畫面最左一根為 0%，和主標的畫在同一個百分比座標"}
      </p>
      <ul class="symbol-options" aria-label="可比較的標的">
        {picker.items.map((item, i) => {
          const added = items.some(({ symbol }) => symbol === item.symbol);
          return (
            <li key={item.symbol} aria-selected={i === picker.index}>
              <button
                type="button"
                aria-label={added ? `${item.symbol} 已在比較中` : `比較 ${item.symbol}`}
                disabled={added || full}
                onClick={() => add(item.symbol)}
              >
                <SymbolLine item={item}>{added ? <Check {...ICON} size={16} /> : <Plus {...ICON} size={16} />}</SymbolLine>
              </button>
            </li>
          );
        })}
      </ul>
      {picker.items.length === 0 && (
        <p class="muted">{services.symbolsFailed.value ? "標的清單無法載入" : picker.query.trim() === "" ? "輸入代碼或名稱" : "找不到符合的標的"}</p>
      )}
    </Dialog>
  );
};
