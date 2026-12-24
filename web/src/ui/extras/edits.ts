/** 版面中籌碼、比較的修改（純函式；存檔衝突時會在別人改過的版本上重放一次）。 */
import type { ChipsKind } from "../../chart";
import { CHIPS_SERIES } from "../../chart/model/extras/chips";
import type { Layout } from "../../data";

export type ChipsItem = NonNullable<Layout["chips"]>[number];
export type CompareItem = NonNullable<Layout["compare"]>[number];
type Edit = (layout: Layout) => Layout;

export const MAX_COMPARE = 3;
/** 藍、棕、橘：深淺色底都看得清楚，且與漲跌的紅綠分得開。 */
export const COMPARE_COLORS = ["#4c6ef5", "#8d6243", "#e8890c"] as const;

export const removeChips =
  (kind: ChipsKind): Edit =>
  (layout) => ({ ...layout, chips: (layout.chips ?? []).filter((item) => item.kind !== kind) });

/** 放回第 at 個位置（復原移除）；已經又加回來時不動。 */
export const insertChips =
  (item: ChipsItem, at: number): Edit =>
  (layout) => {
    const chips = [...(layout.chips ?? [])];
    if (chips.some(({ kind }) => kind === item.kind)) return layout;
    chips.splice(at, 0, item);
    return { ...layout, chips };
  };

/** 已開就關、沒開就開（第一個序列）。 */
export const toggleChips =
  (kind: ChipsKind): Edit =>
  (layout) => {
    const chips = layout.chips ?? [];
    const rest = chips.filter((item) => item.kind !== kind);
    return { ...layout, chips: rest.length < chips.length ? rest : [...chips, { kind, series: CHIPS_SERIES[kind][0] as ChipsItem["series"] }] };
  };

export const patchChips =
  (kind: ChipsKind, patch: Partial<Pick<ChipsItem, "series" | "visible">>): Edit =>
  (layout) => ({ ...layout, chips: (layout.chips ?? []).map((item) => (item.kind === kind ? { ...item, ...patch } : item)) });

/** 比較只能用百分比座標；已滿或已在清單中時原樣傳回。 */
export const addCompare =
  (symbol: string): Edit =>
  (layout) => {
    const compare = layout.compare ?? [];
    if (compare.length >= MAX_COMPARE || compare.some((item) => item.symbol === symbol)) return layout;
    const color = COMPARE_COLORS.find((c) => !compare.some((item) => item.color === c)) ?? COMPARE_COLORS[0];
    return { ...layout, compare: [...compare, { symbol, color }], price_scale: "percent" };
  };

/** restore：移掉最後一檔時要還原的座標。 */
export const removeCompare =
  (symbol: string, restore: NonNullable<Layout["price_scale"]>): Edit =>
  (layout) => {
    const compare = layout.compare ?? [];
    const rest = compare.filter((item) => item.symbol !== symbol);
    if (rest.length === compare.length) return layout;
    return { ...layout, compare: rest, ...(rest.length === 0 && { price_scale: restore }) };
  };

export const patchCompare =
  (symbol: string, patch: Partial<Pick<CompareItem, "color" | "visible">>): Edit =>
  (layout) => ({ ...layout, compare: (layout.compare ?? []).map((item) => (item.symbol === symbol ? { ...item, ...patch } : item)) });
