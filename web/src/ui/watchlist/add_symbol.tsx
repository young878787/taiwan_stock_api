/** 「＋」：搜尋並加入標的，加入後留在原地可接著加下一檔。 */
import { Check, Plus } from "lucide-preact";
import { useEffect, useRef } from "preact/hooks";

import { ICON } from "../common/icon_button";
import { Popover } from "../common/popover";
import { SymbolLine } from "../common/symbol_line";
import { useSymbolPicker } from "../common/symbol_picker";
import type { Services } from "../services";
import { MAX_SYMBOLS, newWatchlist } from "../state/defaults";
import { add } from "./edit";

function Picker({ services }: { services: Services }) {
  const { watchlists, chart, recents, symbols } = services;
  const list = watchlists.current.value;
  const members = new Set(list?.symbols);
  const input = useRef<HTMLInputElement>(null);
  const requested = chart.requested.value;
  const suggested = [requested, ...recents.list.value.filter((code) => code !== requested)];

  const addOne = (symbol: string) => {
    if (list) watchlists.update(add(symbol));
    else watchlists.create(newWatchlist("自選", [symbol]));
    input.current?.focus();
    input.current?.select();
  };
  const picker = useSymbolPicker({
    symbols: symbols.value,
    suggested: suggested.flatMap((code) => symbols.value.find((s) => s.symbol === code) ?? []),
    onPick: addOne,
  });
  // 浮層量好位置後才看得見，看不見時不能聚焦
  useEffect(() => {
    const frame = requestAnimationFrame(() => input.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, []);

  const full = members.size >= MAX_SYMBOLS;
  return (
    <div class="add-symbol">
      <input {...picker.input} ref={input} type="text" aria-label="要加入的標的" placeholder="代碼或名稱" onKeyDown={picker.onKey} />
      {full && <p class="muted">一份清單最多 {MAX_SYMBOLS} 檔</p>}
      <ul class="symbol-options" aria-label="可加入的標的">
        {picker.items.map((item, i) => {
          const added = members.has(item.symbol);
          return (
            <li key={item.symbol} aria-selected={i === picker.index}>
              <button
                type="button"
                aria-label={added ? `${item.symbol} 已在清單中` : `加入 ${item.symbol}`}
                disabled={added || full}
                onClick={() => addOne(item.symbol)}
              >
                <SymbolLine item={item}>{added ? <Check {...ICON} size={16} /> : <Plus {...ICON} size={16} />}</SymbolLine>
              </button>
            </li>
          );
        })}
      </ul>
      {picker.items.length === 0 && <p class="muted">{services.symbolsFailed.value ? "標的清單無法載入" : "找不到符合的標的"}</p>}
    </div>
  );
}

export function AddSymbol({ services }: { services: Services }) {
  return (
    <Popover label="加入標的" align="end" keepOpen trigger={<Plus {...ICON} />}>
      <Picker services={services} />
    </Popover>
  );
}
