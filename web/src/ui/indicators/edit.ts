/** 指標清單的修改（純函式，交給 layouts.update）。 */
import type { ChipsKind } from "../../chart";
import type { Layout } from "../../data";
import { defaultParams } from "../../indicators/catalog";
import { appendIndicator, keepColors } from "../state/layout_edit";
import type { Entry } from "./search";

export type Item = Layout["indicators"][number];
export type LayoutEdit = (layout: Layout) => Layout;

const FIRST_SERIES = { institutional: "total", margin: "margin_balance" } as const;

export const chipsShown = (layout: Layout | null | undefined, kind: string): boolean =>
  layout?.chips?.some((item) => item.kind === kind && item.visible !== false) ?? false;

/** 每種籌碼副圖最多一個：已經有但隱藏時改為顯示。 */
const showChips =
  (kind: ChipsKind): LayoutEdit =>
  (layout) => {
    if (chipsShown(layout, kind)) return layout;
    const chips = layout.chips ?? [];
    return {
      ...layout,
      chips: chips.some((item) => item.kind === kind)
        ? chips.map((item) => (item.kind === kind ? { ...item, visible: true } : item))
        : [...chips, { kind, series: FIRST_SERIES[kind] }],
    };
  };

export const addEntry = ({ kind, id }: Entry): LayoutEdit =>
  kind === "chips" ? showChips(id as ChipsKind) : appendIndicator({ id, params: defaultParams(id) });

/** 把第 from 個移到第 to 個；該位置已經不是同一個指標（別處改過）就不動。 */
export const moveIndicator =
  (target: Item, from: number, to: number): LayoutEdit =>
  (layout) => {
    if (from === to || to < 0 || to >= layout.indicators.length) return layout;
    if (JSON.stringify(layout.indicators[from]) !== JSON.stringify(target)) return layout;
    const indicators = [...layout.indicators];
    indicators.splice(to, 0, ...indicators.splice(from, 1));
    return { ...layout, indicators: keepColors(layout.indicators, indicators) };
  };
