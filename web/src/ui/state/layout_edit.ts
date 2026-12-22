/** 版面內容的修改。以內容比對目標：套到別的分頁改過的版本上時，索引可能已經移位。 */
import type { Layout } from "../../data";

type Item = Layout["indicators"][number];

export const MAX_INDICATORS = 20;

/** next 為 null 時移除。at＝原本的位置：有兩個一模一樣的指標時認得是哪一個。 */
export const replaceIndicator =
  (target: Item, next: Item | null, at = -1) =>
  (layout: Layout): Layout => {
    const wanted = JSON.stringify(target);
    const same = (item: Item | undefined) => JSON.stringify(item) === wanted;
    const index = same(layout.indicators[at]) ? at : layout.indicators.findIndex(same);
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
