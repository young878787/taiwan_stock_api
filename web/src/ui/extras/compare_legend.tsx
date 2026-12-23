/** 主圖圖例中的比較標的：每檔一列；改色、切換成主標的、隱藏、移除，以及再加一檔。 */
import { Eye, EyeOff, Plus, X } from "lucide-preact";
import type { FunctionComponent } from "preact";

import type { CrosshairInfo } from "../../chart";
import { IconButton } from "../common/icon_button";
import { isNarrow } from "../common/narrow";
import { Popover } from "../common/popover";
import { SWATCHES } from "../drawing/colors";
import { directionOf, formatPercent } from "../format/quote";
import type { Services } from "../services";
import { MAX_COMPARE, type CompareItem } from "./edits";

const SMALL = { size: 14, strokeWidth: 1.75, "aria-hidden": true } as const;

function Row({ services, item, value }: { services: Services; item: CompareItem; value: NonNullable<CrosshairInfo["compare"]>[number] | undefined }) {
  const { extras } = services;
  const { symbol, color } = item;
  const visible = item.visible ?? true;
  const state = extras.compare.value[symbol];
  const name = services.symbols.value.find((s) => s.symbol === symbol)?.name ?? "";
  return (
    <div class={visible ? "legend-row" : "legend-row off"} data-testid={`compare-${symbol}`}>
      {isNarrow() ? (
        <span class="ext-dot" style={{ background: color }} />
      ) : (
        <Popover label={`${symbol} 的顏色`} triggerClass="ext-swatch" trigger={<span style={{ background: color }} />} keepOpen>
        <div class="swatches">
          {SWATCHES.map(([label, swatch]) => (
            <button
              key={swatch}
              type="button"
              class="swatch"
              style={{ "--swatch": swatch }}
              aria-label={label}
              title={label}
              aria-pressed={color === swatch}
              onClick={() => extras.patchCompare(symbol, { color: swatch })}
            />
          ))}
        </div>
      </Popover>
      )}
      {isNarrow() ? (
        <span class="legend-name">{symbol}</span>
      ) : (
        <button type="button" class="ext-name legend-name" title={`切換到 ${symbol}`} onClick={() => services.openSymbol(symbol)}>
          <span class="code">{symbol}</span> {name}
        </button>
      )}
      {state === "loading" && <span class="muted">載入中…</span>}
      {state === "error" && (
        <span role="alert">
          載入失敗・
          <button type="button" class="ext-link" onClick={() => extras.retryCompare(symbol)}>
            重試
          </button>
        </span>
      )}
      {visible && state === "ready" && value && (
        <>
          <span class={directionOf(value.changePct)}>{formatPercent(value.changePct)}</span>
          {value.since && <span class="muted">自 {value.since} 起</span>}
        </>
      )}
      <span class="legend-actions">
        <IconButton label={`${visible ? "隱藏" : "顯示"}比較 ${symbol}`} onClick={() => extras.patchCompare(symbol, { visible: !visible })}>
          {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
        </IconButton>
        <IconButton label={`移除比較 ${symbol}`} onClick={() => extras.removeCompare(symbol)}>
          <X {...SMALL} />
        </IconButton>
      </span>
    </div>
  );
}

export const CompareLegend: FunctionComponent<{ services: Services; info: CrosshairInfo | null }> = ({ services, info }) => {
  const layout = services.layouts.current.value;
  const items = layout?.compare ?? [];
  if (items.length === 0) return null;
  return (
    <>
      {items.map((item) => (
        <Row key={item.symbol} services={services} item={item} value={info?.compare?.find((c) => c.symbol === item.symbol)} />
      ))}
      <div class="legend-row">
        {items.length < MAX_COMPARE && !isNarrow() && (
          <button type="button" class="ext-add" onClick={() => (services.dialog.value = { kind: "compare" })}>
            <Plus {...SMALL} />
            新增比較
          </button>
        )}
        {layout?.adjust !== "forward" && (
          <span class="muted" title="除息跳空會算成下跌；改用前復權可避免">
            未含息
          </span>
        )}
      </div>
    </>
  );
};
