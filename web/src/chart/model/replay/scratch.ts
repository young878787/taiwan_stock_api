/**
 * 重播中的線條：暫時的，只活在記憶體，有自己的復原／重做；正式線條只能看，不會被改到。
 * 圖上的線＝（要顯示時）正式線條的唯讀副本＋重播中新增的線。
 */
import type { DrawingItem } from "../../../data";

export interface Scratch {
  /** 圖上該有的全部線條。 */
  items(): DrawingItem[];
  /** 重播中新增的線（離開時可保留的）。 */
  added(): readonly DrawingItem[];
  /** 圖上的線條被使用者改動後呼叫；只記下新增的線。 */
  record(items: readonly DrawingItem[]): void;
  /** 顯示正式線條；空陣列＝隱藏。 */
  showSaved(items: readonly DrawingItem[]): void;
  undo(): boolean;
  redo(): boolean;
  history(): { undo: number; redo: number };
}

export function createScratch(): Scratch {
  let saved: DrawingItem[] = [];
  /** 看過的正式線條：關掉顯示後仍不得算成新增的。 */
  const savedIds = new Set<string>();
  let added: readonly DrawingItem[] = [];
  let past: (readonly DrawingItem[])[] = [];
  let future: (readonly DrawingItem[])[] = [];

  return {
    items: () => [...saved, ...added],
    added: () => added,
    record(items) {
      const next = items.filter((item) => !savedIds.has(item.id));
      if (next.length === added.length && next.every((item, i) => item === added[i])) return;
      past = [...past, added];
      future = [];
      added = next;
    },
    showSaved(items) {
      for (const item of items) savedIds.add(item.id);
      saved = items.map((item) => ({ ...item, locked: true }));
    },
    undo() {
      const previous = past.at(-1);
      if (!previous) return false;
      past = past.slice(0, -1);
      future = [...future, added];
      added = previous;
      return true;
    },
    redo() {
      const next = future.at(-1);
      if (!next) return false;
      future = future.slice(0, -1);
      past = [...past, added];
      added = next;
      return true;
    },
    history: () => ({ undo: past.length, redo: future.length }),
  };
}
