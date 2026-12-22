/** 版面的指標組合：新增、移除、顯示切換、改參數（當下重算）。 */
import type { Layout } from "../../data";
import { catalog, defaultParams } from "../../indicators/catalog";
import { IndicatorParamsForm } from "../../indicators/IndicatorParamsForm";
import type { IndicatorParams } from "../../indicators";
import type { Services } from "../services";

type Item = Layout["indicators"][number];

const MAX_INDICATORS = 20;

/** 以內容比對目標（套到別的分頁改過的版本上時，索引可能已經移位）。 */
const change =
  (target: Item, next: Item | null) =>
  (layout: Layout): Layout => {
    const wanted = JSON.stringify(target);
    const index = layout.indicators.findIndex((item) => JSON.stringify(item) === wanted);
    if (index < 0) return layout;
    const indicators = [...layout.indicators];
    if (next) indicators[index] = next;
    else indicators.splice(index, 1);
    return { ...layout, indicators };
  };

const append =
  (item: Item) =>
  (layout: Layout): Layout =>
    layout.indicators.length >= MAX_INDICATORS ? layout : { ...layout, indicators: [...layout.indicators, item] };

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
          if (id) layouts.update(append({ id, params: defaultParams(id) }));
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
                    onChange={(e) => layouts.update(change(item, { ...item, visible: e.currentTarget.checked }))}
                  />
                  {name}
                </label>
                <button type="button" aria-label={`移除 ${name}`} onClick={() => layouts.update(change(item, null))}>
                  ×
                </button>
              </div>
              {spec && (
                <IndicatorParamsForm
                  indicatorId={item.id}
                  params={item.params as IndicatorParams}
                  onChange={(params) => layouts.update(change(item, { ...item, params }))}
                />
              )}
            </li>
          );
        })}
      </ul>
      {items.length === 0 && <p class="muted">尚未套用指標</p>}
    </div>
  );
}
