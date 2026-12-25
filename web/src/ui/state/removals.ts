/** 移除與取代：做完在通知裡給「復原」，按錯了不必重找標的、重設參數。 */
import type { ChipsKind } from "../../chart";
import type { Layout, Watchlist } from "../../data";
import { insertChips, removeChips } from "../extras/edits";
import { applyIndicators } from "../indicators/templates";
import { groupsOf, place, remove } from "../watchlist/edit";
import type { Collection, Named } from "./collection";
import { clearIndicators, countIndicators, insertIndicator, replaceIndicator, restoreIndicators } from "./layout_edit";

type Item = Layout["indicators"][number];
type Target<T extends Named> = Pick<Collection<T>, "items" | "selectedId" | "current" | "select" | "update">;

/** 復原一步；做不到時回傳原因。 */
type Undo = () => string | null;

interface Deps {
  layouts: Target<Layout>;
  watchlists: Target<Watchlist>;
  notify: (message: string, alert?: boolean, undo?: () => void) => void;
  /** 移除圖上的線條。kept＝因鎖定而留下的條數；undo 在那之後又改過線條時回傳 false。 */
  removeLines: () => { count: number; kept: number; undo: (() => boolean) | null };
}

export function createRemovals({ layouts, watchlists, notify, removeLines }: Deps) {
  /** 改目前這一份；沒有變化時回傳 null。復原套回同一份，期間換過版面或清單就先切回去。 */
  const apply = <T extends Named>(target: Target<T>, edit: (doc: T) => T, restore: (doc: T) => T): Undo | null => {
    const before = target.current.peek();
    target.update(edit);
    if (!before || target.current.peek() === before) return null;
    return () => {
      if (!target.items.peek().some(({ id }) => id === before.id)) return "原本那一份已刪除，無法復原";
      if (target.selectedId.peek() !== before.id) target.select(before.id);
      target.update(restore);
      return null;
    };
  };
  const announce = (message: string, undos: readonly Undo[]): void => {
    const undo = () => {
      const problems = undos.flatMap((run) => run() ?? []);
      if (problems.length > 0) notify(problems.join("；"), true);
    };
    notify(message, false, undos.length > 0 ? undo : undefined);
  };
  const change = <T extends Named>(target: Target<T>, edit: (doc: T) => T, restore: (doc: T) => T, message: string): void => {
    const undo = apply(target, edit, restore);
    if (undo) announce(message, [undo]);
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
    /** 垃圾桶：一次移除線條、指標（含籌碼副圖）或兩者，只發一則通知、一次復原。 */
    clear(what: { lines?: boolean; indicators?: boolean }): void {
      const done: string[] = [];
      const undos: Undo[] = [];
      const lines = what.lines ? removeLines() : null;
      if (lines && lines.count > 0) {
        done.push(`${lines.count} 條線`);
        const { undo } = lines;
        if (undo) undos.push(() => (undo() ? null : "線條之後又改過，沒有復原；可用「復原」逐步退回"));
      }
      const layout = layouts.current.peek();
      const count = what.indicators && layout ? countIndicators(layout) : 0;
      const undo = layout && count > 0 ? apply(layouts, clearIndicators, restoreIndicators(layout)) : null;
      if (undo) {
        done.push(`${count} 個指標`);
        undos.push(undo);
      }
      if (done.length > 0) announce(`已移除 ${done.join("、")}${lines?.kept ? `，保留 ${lines.kept} 條已鎖定的線` : ""}`, undos);
    },
  };
}
