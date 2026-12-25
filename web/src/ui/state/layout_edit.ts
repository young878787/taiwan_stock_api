/** 版面內容的修改。以內容比對目標：套到別的分頁改過的版本上時，索引可能已經移位。 */
import type { Layout } from "../../data";

type Item = Layout["indicators"][number];

export const MAX_INDICATORS = 20;

/**
 * 換了位置的指標記住原本的預設線色，新加入的挑沒人用的：少一條均線時，其他均線不會跟著換色。
 * 以物件本身認出同一個指標，所以 after 裡沒改過的要沿用 before 的物件。
 */
export function keepColors(before: readonly Item[], after: readonly Item[]): Item[] {
  const colorOf = (item: Item, index: number) => item.color_index ?? index;
  const used = new Set(after.flatMap((item) => (before.includes(item) ? [colorOf(item, before.indexOf(item))] : [])));
  return after.map((item, index) => {
    const from = before.indexOf(item);
    let color = from < 0 ? index : colorOf(item, from);
    if (from < 0) {
      if (item.color_index !== undefined) return item;
      if (used.has(color)) color = Array.from({ length: MAX_INDICATORS }, (_, i) => i).find((i) => !used.has(i)) ?? index;
      used.add(color);
    }
    return colorOf(item, index) === color ? item : { ...item, color_index: color };
  });
}

/** next 為 null 時移除。at＝原本的位置：有兩個一模一樣的指標時認得是哪一個。 */
export const replaceIndicator =
  (target: Item, next: Item | null, at = -1) =>
  (layout: Layout): Layout => {
    const wanted = JSON.stringify(target);
    const same = (item: Item | undefined) => JSON.stringify(item) === wanted;
    const index = same(layout.indicators[at]) ? at : layout.indicators.findIndex(same);
    if (index < 0) return layout;
    const indicators = [...layout.indicators];
    if (next) {
      indicators[index] = next;
      return { ...layout, indicators };
    }
    indicators.splice(index, 1);
    return { ...layout, indicators: keepColors(layout.indicators, indicators) };
  };

/** 放回第 at 個位置（復原移除）；已滿時不加。 */
export const insertIndicator =
  (item: Item, at: number) =>
  (layout: Layout): Layout => {
    if (layout.indicators.length >= MAX_INDICATORS) return layout;
    const indicators = [...layout.indicators];
    indicators.splice(at, 0, item);
    return { ...layout, indicators: keepColors(layout.indicators, indicators) };
  };

export const appendIndicator =
  (item: Item) =>
  (layout: Layout): Layout =>
    layout.indicators.length >= MAX_INDICATORS ? layout : { ...layout, indicators: keepColors(layout.indicators, [...layout.indicators, item]) };

/** 使用者眼中的指標數：籌碼副圖也算。 */
export const countIndicators = (layout: Layout): number => layout.indicators.length + (layout.chips?.length ?? 0);

export const clearIndicators = (layout: Layout): Layout => ({ ...layout, indicators: [], ...(layout.chips && { chips: [] }) });

/** 放回清空前的指標；清空後才加的接在後面，不蓋掉。 */
export const restoreIndicators =
  ({ indicators, chips = [] }: Layout) =>
  (layout: Layout): Layout => {
    const known = new Set(indicators.map((item) => JSON.stringify(item)));
    const added = layout.indicators.filter((item) => !known.has(JSON.stringify(item)));
    const addedChips = (layout.chips ?? []).filter(({ kind }) => !chips.some((item) => item.kind === kind));
    return {
      ...layout,
      indicators: [...indicators, ...added].slice(0, MAX_INDICATORS),
      ...((layout.chips || chips.length > 0) && { chips: [...chips, ...addedChips] }),
    };
  };
