/** 副圖按鈕對版面內容的修改；指標與籌碼副圖共用同一組操作。 */
import type { PaneKey, PaneView } from "../../chart";
import type { Layout } from "../../data";
import { keepColors, replaceIndicator } from "../state/layout_edit";

export type SubKey = PaneView["key"];
type Edit = (layout: Layout) => Layout;
type Size = NonNullable<Layout["indicators"][number]["pane"]>;

export const samePane = (a: PaneKey | null | undefined, b: PaneKey | null | undefined): boolean => {
  if (!a || !b) return false;
  if (a.kind === "indicator") return b.kind === "indicator" && a.index === b.index;
  if (a.kind === "chips") return b.kind === "chips" && a.chips === b.chips;
  return b.kind === "main";
};

/** 保存在版面裡的高度與收合。 */
export function paneSize(layout: Layout | null, key: PaneKey): Size {
  if (key.kind === "indicator") return layout?.indicators[key.index]?.pane ?? {};
  return key.kind === "chips" ? (layout?.chips?.find(({ kind }) => kind === key.chips)?.pane ?? {}) : {};
}

const swap = <T>(list: readonly T[], a: number, b: number): T[] => {
  const next = [...list];
  [next[a], next[b]] = [list[b] as T, list[a] as T];
  return next;
};

/** shown＝畫面上那份版面：索引以它為準，再用內容比對找到要改的那一個（別的分頁可能剛改過順序）。 */
export const resizePane =
  (shown: Layout, key: PaneKey, changes: Size): Edit =>
  (layout) => {
    if (key.kind === "chips") {
      return { ...layout, chips: (layout.chips ?? []).map((item) => (item.kind === key.chips ? { ...item, pane: { ...item.pane, ...changes } } : item)) };
    }
    const item = key.kind === "indicator" ? shown.indicators[key.index] : undefined;
    return item ? replaceIndicator(item, { ...item, pane: { ...item.pane, ...changes } })(layout) : layout;
  };

export const removePane =
  (shown: Layout, key: SubKey): Edit =>
  (layout) => {
    if (key.kind === "chips") return { ...layout, chips: (layout.chips ?? []).filter(({ kind }) => kind !== key.chips) };
    const item = shown.indicators[key.index];
    return item ? replaceIndicator(item, null)(layout) : layout;
  };

/** 兩個副圖對調；不同組（指標、籌碼）不能對調。 */
export const swapPanes =
  (shown: Layout, a: SubKey, b: SubKey): Edit =>
  (layout) => {
    if (a.kind === "chips" && b.kind === "chips") {
      const chips = layout.chips ?? [];
      const [i, j] = [a, b].map((key) => chips.findIndex(({ kind }) => kind === key.chips)) as [number, number];
      return i < 0 || j < 0 ? layout : { ...layout, chips: swap(chips, i, j) };
    }
    if (a.kind !== "indicator" || b.kind !== "indicator") return layout;
    const [i, j] = [a, b].map((key) => {
      const wanted = JSON.stringify(shown.indicators[key.index]);
      const same = JSON.stringify(layout.indicators[key.index]) === wanted;
      return same ? key.index : layout.indicators.findIndex((item) => JSON.stringify(item) === wanted);
    }) as [number, number];
    return i < 0 || j < 0 ? layout : { ...layout, indicators: keepColors(layout.indicators, swap(layout.indicators, i, j)) };
  };

/** 同一組裡上面與下面的副圖。panes 由上到下。 */
export function neighbours(panes: readonly PaneView[], key: SubKey): { up: SubKey | null; down: SubKey | null } {
  const group = panes.filter((pane) => pane.key.kind === key.kind).map((pane) => pane.key);
  const at = group.findIndex((other) => samePane(other, key));
  return { up: (at > 0 && group[at - 1]) || null, down: (at >= 0 && group[at + 1]) || null };
}
