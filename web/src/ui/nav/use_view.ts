/** 圖表的導覽狀態（在不在最新、自動縮放、最大化）→ 元件狀態。 */
import { useEffect, useState } from "preact/hooks";

import type { ViewState } from "../../chart";
import type { Services } from "../services";

/** 圖表還沒掛上時為 null。 */
export function useViewState({ chart }: Services): ViewState | null {
  const port = chart.port.value;
  const [state, setState] = useState<ViewState | null>(null);
  useEffect(() => {
    const read = () => setState(port?.getViewState() ?? null);
    read();
    return port?.onViewState(read);
  }, [port]);
  return state;
}
