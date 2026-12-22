/**
 * 指令面板：一個輸入框同時找標的、週期、指令。
 * 對話框一直掛著，開啟在按鍵事件之內同步完成，第一個字（含輸入法）才落得進輸入框。
 */
import { effect } from "@preact/signals";
import { Search } from "lucide-preact";
import { useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";

import { ICON } from "../common/icon_button";
import { SymbolLine } from "../common/symbol_line";
import type { Services } from "../services";
import { COMMON, commandsOf } from "./commands";
import { findEntries, type Entry, type Section } from "./parse";

const NARROW = "(max-width: 760px)";
const optionId = (index: number) => `cmd-option-${index}`;

function EntryLine({ entry }: { entry: Entry }) {
  if (entry.kind === "symbol") return <SymbolLine item={entry.item} />;
  const { name, keys } = entry.kind === "interval" ? entry : entry.command;
  return (
    <>
      <span class="cmd-name">{name}</span>
      {keys && <kbd>{keys}</kbd>}
    </>
  );
}

export function CommandPalette({ services, onIndicators }: { services: Services; onIndicators: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const composing = useRef(false);
  const shown = useRef<Section[]>([]);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const state = services.dialog.value;
  const mode = state?.kind === "palette" ? state.mode : null;

  useLayoutEffect(
    () =>
      effect(() => {
        const open = services.dialog.value?.kind === "palette";
        const [box, field] = [dialog.current, input.current];
        if (!box || !field || box.open === open) return;
        if (open) {
          box.showModal();
          field.focus();
          return;
        }
        box.close();
        composing.current = false;
        setQuery("");
        setActive(0);
      }),
    [services],
  );

  const requested = services.chart.requested.value;
  const symbols = services.symbols.value;
  const recents = services.recents.list.value;
  // 指令的名稱與開關狀態以打開當時為準
  const commands = useMemo(
    () => (mode ? commandsOf(services, { openIndicators: onIndicators, narrow: window.matchMedia(NARROW).matches }) : []),
    [mode],
  );
  let sections: Section[] = [];
  if (mode) {
    const recent = recents.flatMap((code) => symbols.find((s) => s.symbol === code && code !== requested) ?? []);
    sections = findEntries(query, mode, { symbols, recent, commands, common: COMMON });
    // 注音組字到一半一定找不到：先留著上一批結果，不閃「找不到」
    if (sections.length === 0 && composing.current) sections = shown.current;
  }
  shown.current = sections;
  const entries = sections.flatMap((section) => section.entries);
  const index = Math.min(active, entries.length - 1);

  const close = () => (services.dialog.value = null);
  const run = (entry: Entry) => {
    // 先關再執行：指令可能要開另一個對話框
    close();
    if (entry.kind === "symbol") services.openSymbol(entry.item.symbol);
    else if (entry.kind === "interval") services.patchLayout({ interval: entry.value });
    else entry.command.run();
  };
  const change = (next: string) => {
    setQuery(next);
    setActive(0);
  };
  const onKeyDown = (event: KeyboardEvent) => {
    event.stopPropagation();
    // 組字中的 Enter、方向鍵屬於輸入法
    if (event.isComposing || event.key === "Process") return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") close();
    else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const step = event.key === "ArrowDown" ? 1 : -1;
      if (entries.length > 0) setActive((index + step + entries.length) % entries.length);
    } else if (event.key === "Enter") {
      const entry = entries[index];
      // 取消預設行為：焦點還給按鈕後，同一次 Enter 不能把它按下去
      if (entry && !event.repeat) run(entry);
    } else return;
    event.preventDefault();
  };

  let position = 0;
  return (
    <dialog
      ref={dialog}
      class="cmd-palette"
      aria-label="指令面板"
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      // mousedown 並取消預設行為：否則同一次點擊會把剛還原的焦點又移走
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        close();
      }}
      onKeyDown={onKeyDown}
    >
      <div class="cmd-field">
        <Search {...ICON} />
        <input
          ref={input}
          type="text"
          role="combobox"
          aria-label="搜尋標的、週期或指令"
          aria-expanded={entries.length > 0}
          aria-controls="cmd-results"
          aria-autocomplete="list"
          aria-activedescendant={entries.length > 0 ? optionId(index) : undefined}
          placeholder={mode === "interval" ? "週期：日、週、月" : "代碼、名稱、週期或指令"}
          autocomplete="off"
          spellcheck={false}
          value={query}
          onInput={(event) => change(event.currentTarget.value)}
          onCompositionStart={() => (composing.current = true)}
          onCompositionEnd={(event) => {
            composing.current = false;
            change(event.currentTarget.value);
          }}
        />
        <button type="button" class="cmd-close" onClick={close}>
          取消
        </button>
      </div>
      {/* 點清單不讓輸入框失焦 */}
      <div id="cmd-results" class="cmd-results" role="listbox" aria-label="結果" onMouseDown={(event) => event.preventDefault()}>
        {sections.map(({ title, entries: rows }) => (
          <div key={title} role="group" aria-label={title}>
            <p aria-hidden="true">{title}</p>
            {rows.map((entry) => {
              const at = position++;
              return (
                <div
                  key={at}
                  id={optionId(at)}
                  class="cmd-option"
                  role="option"
                  aria-selected={at === index}
                  ref={(node) => {
                    if (at === index) node?.scrollIntoView({ block: "nearest" });
                  }}
                  onClick={() => run(entry)}
                  onMouseMove={() => at !== index && setActive(at)}
                >
                  <EntryLine entry={entry} />
                </div>
              );
            })}
          </div>
        ))}
      </div>
      {mode && entries.length === 0 && (
        <p class="cmd-none" role="status">
          {services.symbolsFailed.value ? "標的清單無法載入" : `找不到「${query.trim()}」`}
        </p>
      )}
    </dialog>
  );
}
