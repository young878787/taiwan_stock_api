/** 移除與取代：做完在通知裡給「復原」，按錯了不必重找標的、重設參數。 */
import type { ChipsKind } from "../../chart";
import type { Layout, Watchlist } from "../../data";
import { insertChips, removeChips } from "../extras/edits";
import { applyIndicators } from "../indicators/templates";
import { groupsOf, place, remove } from "../watchlist/edit";
import type { Collection, Named } from "./collection";
import { insertIndicator, replaceIndicator } from "./layout_edit";

type Item = Layout["indicators"][number];
type Target<T extends Named> = Pick<Collection<T>, "items" | "selectedId" | "current" | "select" | "update">;

interface Deps {
  layouts: Target<Layout>;
  watchlists: Target<Watchlist>;
  notify: (message: string, alert?: boolean, undo?: () => void) => void;
}

export function createRemovals({ layouts, watchlists, notify }: Deps) {
  /** 改目前這一份；有變化才通知。復原套回同一份，期間換過版面或清單就先切回去。 */
  const change = <T extends Named>(target: Target<T>, edit: (doc: T) => T, restore: (doc: T) => T, message: string): void => {
    const before = target.current.peek();
    target.update(edit);
    if (!before || target.current.peek() === before) return;
    notify(message, false, () => {
      if (!target.items.peek().some(({ id }) => id === before.id)) return notify("原本那一份已刪除，無法復原", true);
      if (target.selectedId.peek() !== before.id) target.select(before.id);
      target.update(restore);
    });
  };

  return {
    symbol(code: string): void {
      const list = watchlists.current.peek();
      const group = list && groupsOf(list).find(({ symbols }) => symbols.includes(code));
      if (!group) return;
      const before = group.symbols[group.symbols.indexOf(code) + 1] ?? null;
      change(watchlists, remove(code), place(code, { section: group.id, before }), `已從「${list.name}」移除 ${code}`);
    },
    /** name：畫面上的名稱，例如「SMA 20」。 */
    indicator(item: Item, index: number, name: string): void {
      change(layouts, replaceIndicator(item, null, index), insertIndicator(item, index), `已移除 ${name}`);
    },
    chips(kind: ChipsKind, name: string): void {
      const chips = layouts.current.peek()?.chips ?? [];
      const index = chips.findIndex((item) => item.kind === kind);
      const item = chips[index];
      if (item) change(layouts, removeChips(kind), insertChips(item, index), `已移除 ${name}`);
    },
    template(name: string, indicators: Item[]): void {
      const previous = layouts.current.peek()?.indicators ?? [];
      change(layouts, applyIndicators(indicators), applyIndicators(previous), `已套用「${name}」，取代原本的指標`);
    },
  };
}
