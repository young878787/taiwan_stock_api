/** 新增指標對話框：搜尋、分類、收藏、樣版。點一列就加入並留在對話框，可以連續加。 */
import { Check, Search, Star } from "lucide-preact";
import type { TargetedKeyboardEvent } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { Dialog } from "../common/dialog";
import { ICON, IconButton } from "../common/icon_button";
import type { Services } from "../services";
import { MAX_INDICATORS } from "../state/layout_edit";
import { addEntry, chipsShown, type Item } from "./edit";
import { readFavorites, toggleFavorite } from "./favorites";
import { CATEGORIES, ENTRIES, matchRank, searchEntries, type Category, type Entry } from "./search";
import { TemplateList, TemplateRows } from "./template_list";
import { applyIndicators, BUILTIN_TEMPLATES, readTemplates, type Template } from "./templates";

type Tab = "favorites" | Category | "templates";
const TABS: readonly (readonly [Tab, string])[] = [["favorites", "收藏"], ...CATEGORIES, ["templates", "樣版"]];
const ADDED_MS = 1600;

interface RowsProps {
  entries: readonly Entry[];
  favorites: readonly string[];
  /** 不能加的原因；可以加時為 null。 */
  blocked: (entry: Entry) => string | null;
  added: string | null;
  onAdd: (entry: Entry) => void;
  onFavorite: (id: string) => void;
}

function Rows({ entries, favorites, blocked, added, onAdd, onFavorite }: RowsProps) {
  return (
    <ul class="ind-rows" aria-label="可加入的指標">
      {entries.map((entry) => {
        const starred = favorites.includes(entry.id);
        const reason = blocked(entry);
        return (
          <li key={entry.id}>
            <button type="button" class="ind-row" data-row disabled={reason !== null} onClick={() => onAdd(entry)}>
              <span>{entry.name}</span>
              <span class="muted">{entry.summary}</span>
              {added === entry.id ? (
                <span class="ind-added">
                  <Check {...ICON} size={14} />
                  已加入
                </span>
              ) : (
                entry.kind === "chips" && reason && <span class="ind-added muted">{reason}</span>
              )}
            </button>
            <IconButton label={`${starred ? "取消收藏" : "收藏"} ${entry.name}`} class={starred ? "ind-star on" : "ind-star"} aria-pressed={starred} onClick={() => onFavorite(entry.id)}>
              <Star {...ICON} size={16} />
            </IconButton>
          </li>
        );
      })}
    </ul>
  );
}

/** 搜尋框 ↓ 到第一列、列之間 ↑／↓、第一列再 ↑ 回搜尋框；在列上直接打字也回搜尋框。 */
function onArrows(event: TargetedKeyboardEvent<HTMLElement>, input: HTMLInputElement | null): void {
  if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey || !input) return;
  const target = event.target as HTMLElement;
  const rows = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("[data-row]:not(:disabled)")];
  const at = rows.indexOf(target.closest("li")?.querySelector("[data-row]") as HTMLButtonElement);
  if (target !== input && at < 0) return;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    if (event.key === "ArrowDown") rows[Math.min(at + 1, rows.length - 1)]?.focus();
    else if (at >= 0) (rows[at - 1] ?? input).focus();
  } else if (event.key === "Enter" && target === input) {
    event.preventDefault();
    // 第一筆停用時（已滿）什麼都不做，不要往下按到樣版
    if (input.value.trim() !== "") event.currentTarget.querySelector<HTMLButtonElement>("[data-row]")?.click();
  } else if (target !== input && event.key.length === 1 && event.key !== " ") {
    // 不攔預設行為：同一次按鍵的字元會落進剛聚焦的搜尋框
    input.focus();
  }
}

export function AddIndicatorDialog({ services, onClose }: { services: Services; onClose: () => void }) {
  const { layouts } = services;
  const layout = layouts.current.value;
  const current = layout?.indicators ?? [];
  const full = current.length >= MAX_INDICATORS;
  const [favorites, setFavorites] = useState(readFavorites);
  const [custom, setCustom] = useState(readTemplates);
  const [tab, setTab] = useState<Tab>(favorites.length > 0 ? "favorites" : "trend");
  const [query, setQuery] = useState("");
  const [added, setAdded] = useState<{ id: string } | null>(null);
  const [note, setNote] = useState("");
  /** 套用過的樣版與套用前的指標，最後套用的在最後；關閉前都可以逐次還原。 */
  const [applied, setApplied] = useState<{ name: string; before: Item[] }[]>([]);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!added) return;
    const timer = setTimeout(() => setAdded(null), ADDED_MS);
    return () => clearTimeout(timer);
  }, [added]);
  // 剛按的那一列停用後會失去焦點
  useEffect(() => {
    if (full) input.current?.focus();
  }, [full]);

  const add = (entry: Entry) => {
    layouts.update(addEntry(entry));
    setAdded({ id: entry.id });
    setNote(`已加入 ${entry.name}`);
  };
  const apply = ({ name, indicators }: Template) => {
    setApplied([...applied, { name, before: current }]);
    layouts.update(applyIndicators(indicators));
    setNote(`已套用「${name}」`);
  };
  const last = applied.at(-1);
  const undo = () => {
    if (!last) return;
    layouts.update(applyIndicators(last.before));
    setApplied(applied.slice(0, -1));
    setNote("已還原");
  };
  const blocked = (entry: Entry): string | null => {
    if (!layout) return "版面還沒載入";
    if (entry.kind === "chips") return chipsShown(layout, entry.id) ? "已在圖上" : null;
    return full ? `最多 ${MAX_INDICATORS} 個指標` : null;
  };

  const searching = query.trim() !== "";
  const entries = searching ? searchEntries(query) : ENTRIES.filter(({ id, category }) => (tab === "favorites" ? favorites.includes(id) : category === tab));
  const templates = searching ? [...BUILTIN_TEMPLATES, ...custom].filter(({ name }) => matchRank([name], query) !== null) : [];
  const rows = <Rows entries={entries} favorites={favorites} blocked={blocked} added={added?.id ?? null} onAdd={add} onFavorite={(id) => setFavorites(toggleFavorite(id))} />;

  return (
    <Dialog title="新增指標" class="ind-add" onClose={onClose}>
      <div class="ind-browse" onKeyDown={(event) => onArrows(event, input.current)}>
        <label class="ind-search">
          <Search {...ICON} size={16} />
          <input
            ref={input}
            // 不用 type="search"：它會先吃掉一次 Esc 來清空文字
            type="text"
            role="searchbox"
            autofocus
            aria-label="搜尋指標"
            placeholder="搜尋名稱或代號，例如 布林、KD、均線"
            value={query}
            onInput={(event) => setQuery(event.currentTarget.value)}
          />
        </label>
        {full && <p class="ind-banner">最多 {MAX_INDICATORS} 個指標，移除一些才能再加</p>}
        {last && (
          <p class="ind-banner">
            <span>已套用「{last.name}」</span>
            <button type="button" class="text-button" onClick={undo}>
              還原
            </button>
          </p>
        )}
        <div class="ind-main">
          <nav aria-label="分類">
            {TABS.map(([id, name]) => (
              <button
                key={id}
                type="button"
                aria-pressed={!searching && tab === id}
                onClick={() => {
                  setTab(id);
                  setQuery("");
                }}
              >
                {name}
              </button>
            ))}
          </nav>
          <div class="ind-list">
            {searching ? (
              <>
                {rows}
                {templates.length > 0 && <h3>樣版</h3>}
                <TemplateRows templates={templates} onApply={apply} />
                {entries.length + templates.length === 0 && <p class="ind-none muted">找不到「{query.trim()}」</p>}
              </>
            ) : tab === "templates" ? (
              <TemplateList current={current} custom={custom} onCustom={setCustom} onApply={apply} onNote={setNote} />
            ) : (
              <>
                {rows}
                {tab === "favorites" && (
                  <p class={favorites.length > 0 ? "muted ind-note" : "muted ind-none"}>
                    {favorites.length > 0 ? "收藏存在這台裝置" : "點指標右邊的星號就會收在這裡；收藏存在這台裝置"}
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      </div>
      <p class="ind-live" role="status">
        {note}
      </p>
    </Dialog>
  );
}
