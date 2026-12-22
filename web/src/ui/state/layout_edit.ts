/** 版面內容的修改。以內容比對目標：套到別的分頁改過的版本上時，索引可能已經移位。 */
import type { Layout } from "../../data";

type Item = Layout["indicators"][number];

export const MAX_INDICATORS = 20;

/** next 為 null 時移除。 */
export const replaceIndicator =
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

export const appendIndicator =
  (item: Item) =>
  (layout: Layout): Layout =>
    layout.indicators.length >= MAX_INDICATORS ? layout : { ...layout, indicators: [...layout.indicators, item] };
