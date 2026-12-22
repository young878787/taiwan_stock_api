/** 右側直軌：切換側欄內容，再按一次收合。窄螢幕改成底部一列，側欄變抽屜。 */
import { List, Shapes, SlidersHorizontal, Table2 } from "lucide-preact";

import { ICON } from "../common/icon_button";

export const TABS = [
  ["watchlist", "自選", List],
  ["indicators", "指標", SlidersHorizontal],
  ["drawings", "物件", Shapes],
  ["data", "資料", Table2],
] as const;
export type Tab = (typeof TABS)[number][0];

export function SideRail({ current, onSelect }: { current: Tab | null; onSelect: (tab: Tab | null) => void }) {
  return (
    <div class="side-rail" role="tablist" aria-label="側欄內容" aria-orientation="vertical">
      {TABS.map(([id, name, Icon]) => (
        <button key={id} type="button" role="tab" aria-selected={current === id} title={name} onClick={() => onSelect(current === id ? null : id)}>
          <Icon {...ICON} />
          <span>{name}</span>
        </button>
      ))}
    </div>
  );
}
