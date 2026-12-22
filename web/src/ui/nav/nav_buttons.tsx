/** 圖上的導覽：「回到最新」按鈕，以及雙擊空白處、拖分隔線之後的保存。 */
import { ChevronsRight } from "lucide-preact";
import { useEffect } from "preact/hooks";

import { ICON, IconButton } from "../common/icon_button";
import type { Services } from "../services";
import { paneSize, resizePane, samePane } from "./pane_edit";
import { useViewState } from "./use_view";

/** 離主圖下緣的距離；重播時讓開置中的控制列。 */
const GAP = 44;
const GAP_REPLAY = 92;

export function NavButtons({ services }: { services: Services }) {
  const port = services.chart.port.value;
  const view = useViewState(services);

  useEffect(() => {
    if (!port) return;
    const { layouts } = services;
    const stopResize = port.onPaneResize((key, height) => {
      const shown = layouts.current.peek();
      if (shown) layouts.update(resizePane(shown, key, { height }));
    });
    const stopActivate = port.onPaneActivate((key, collapse) => {
      const shown = layouts.current.peek();
      if (!collapse) return port.setPaneState(key, samePane(port.getViewState().maximized, key) ? "normal" : "maximized");
      if (!shown || key.kind === "main") return;
      layouts.update(resizePane(shown, key, { collapsed: !paneSize(shown, key).collapsed }));
    });
    return () => {
      stopResize();
      stopActivate();
    };
  }, [port, services]);

  if (!port || !view?.plot || view.atLatest) return null;
  const gap = services.chart.replay.date.value === null ? GAP : GAP_REPLAY;
  return (
    <IconButton
      class="nav-latest"
      label="回到最新"
      hint="回到最新（End）"
      style={{ right: `${view.plot.right + 12}px`, top: `${view.plot.bottom - gap}px` }}
      onClick={() => port.scrollToLatest(!window.matchMedia("(prefers-reduced-motion: reduce)").matches)}
    >
      <ChevronsRight {...ICON} />
    </IconButton>
  );
}
