/** 版面的指標組合：新增、移除、顯示切換、改參數（當下重算）。 */
import { catalog, defaultParams } from "../../indicators/catalog";
import { IndicatorParamsForm } from "../../indicators/IndicatorParamsForm";
import type { IndicatorParams } from "../../indicators";
import { openIndicators } from "../indicators/entry";
import type { Services } from "../services";
import { EmptyIndicators } from "../shell/empty";
import { appendIndicator, MAX_INDICATORS, replaceIndicator } from "../state/layout_edit";

export function IndicatorPanel({ services }: { services: Services }) {
  const { layouts } = services;
  const items = layouts.current.value?.indicators ?? [];
  return (
    <div class="indicators">
      <select
        aria-label="新增指標"
        value=""
        disabled={items.length >= MAX_INDICATORS}
        onChange={(e) => {
          const id = e.currentTarget.value;
          e.currentTarget.value = "";
          if (id) layouts.update(appendIndicator({ id, params: defaultParams(id) }));
        }}
      >
        <option value="">新增指標…</option>
        {catalog.indicators.map((spec) => (
          <option key={spec.id} value={spec.id}>
            {spec.name}
          </option>
        ))}
      </select>
      <ul aria-label="已套用指標">
        {items.map((item, i) => {
          const spec = catalog.indicators.find((s) => s.id === item.id);
          const name = spec?.name ?? `未知指標 ${item.id}`;
          return (
            <li key={`${i}-${item.id}`}>
              <div class="indicator-head">
                <label>
                  <input
                    type="checkbox"
                    checked={item.visible ?? true}
                    onChange={(e) => layouts.update(replaceIndicator(item, { ...item, visible: e.currentTarget.checked }))}
                  />
                  {name}
                </label>
                <button type="button" aria-label={`移除 ${name}`} onClick={() => layouts.update(replaceIndicator(item, null))}>
                  ×
                </button>
              </div>
              {spec && (
                <IndicatorParamsForm
                  indicatorId={item.id}
                  params={item.params as IndicatorParams}
                  onChange={(params) => layouts.update(replaceIndicator(item, { ...item, params }))}
                />
              )}
            </li>
          );
        })}
      </ul>
      {items.length === 0 && <EmptyIndicators services={services} onAdd={() => openIndicators(services, () => {})} />}
    </div>
  );
}
