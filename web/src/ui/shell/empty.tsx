/** 沒有內容時的說明與下一步。 */
import { SlidersHorizontal, Star } from "lucide-preact";
import type { ComponentChildren } from "preact";

import { ICON } from "../common/icon_button";
import { applyIndicators, BUILTIN_TEMPLATES, type Template } from "../indicators/templates";
import type { Services } from "../services";
import { addToWatchlist } from "../watchlist/edit";

const MA_TEMPLATE = BUILTIN_TEMPLATES[0] as Template;
const LARGE = { ...ICON, size: 28 } as const;

export function EmptyState({ icon, title, children }: { icon: ComponentChildren; title: string; children?: ComponentChildren }) {
  return (
    <div class="empty">
      {icon}
      <p>{title}</p>
      {children}
    </div>
  );
}

export function EmptyWatchlist({ services }: { services: Services }) {
  const symbol = services.chart.requested.value;
  return (
    <EmptyState icon={<Star {...LARGE} />} title="還沒有自選股">
      <button type="button" class="shell-primary" onClick={() => addToWatchlist(services.watchlists, symbol)}>
        加入 {symbol}
      </button>
    </EmptyState>
  );
}

export function EmptyIndicators({ services, onAdd }: { services: Services; onAdd: () => void }) {
  return (
    <EmptyState icon={<SlidersHorizontal {...LARGE} />} title="還沒有指標">
      <div class="shell-actions">
        <button type="button" class="shell-primary" onClick={onAdd}>
          新增指標
        </button>
        <button type="button" onClick={() => services.layouts.update(applyIndicators(MA_TEMPLATE.indicators))}>
          套用均線組
        </button>
      </div>
    </EmptyState>
  );
}
