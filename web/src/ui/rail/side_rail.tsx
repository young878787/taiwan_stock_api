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

const STEPS: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };

export function SideRail({ current, onSelect }: { current: Tab | null; onSelect: (tab: Tab | null) => void }) {
  // 分頁只佔一個 Tab 停留點，之間用方向鍵切換
  const onKeyDown = (event: KeyboardEvent & { currentTarget: HTMLElement }) => {
    const step = STEPS[event.key];
    if (step === undefined || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    // 方向鍵在別處是平移圖表、換標的
    event.preventDefault();
    event.stopPropagation();
    const tabs = [...event.currentTarget.querySelectorAll<HTMLElement>("[role=tab]")];
    const next = (tabs.indexOf(document.activeElement as HTMLElement) + step + TABS.length) % TABS.length;
    tabs[next]?.focus();
    onSelect((TABS[next] as (typeof TABS)[number])[0]);
  };
  return (
    <div class="side-rail" role="tablist" aria-label="側欄內容" aria-orientation="vertical" onKeyDown={onKeyDown}>
      {TABS.map(([id, name, Icon]) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={current === id}
          tabIndex={id === (current ?? TABS[0][0]) ? 0 : -1}
          title={name}
          onClick={() => onSelect(current === id ? null : id)}
        >
          <Icon {...ICON} />
          <span>{name}</span>
        </button>
      ))}
    </div>
  );
}
