/** 圖上的導覽：「回到最新」按鈕，以及雙擊空白處、拖分隔線之後的保存。 */
import { ChevronsRight } from "lucide-preact";
import { useEffect } from "preact/hooks";

import { ICON, IconButton } from "../common/icon_button";
import type { Services } from "../services";
import { paneSize, resizePane, samePane } from "./pane_edit";
import { useViewState } from "./use_view";

/** 離主圖下緣的距離。 */
const GAP = 44;
/** 重播時至少離圖表區下緣這麼遠，讓開控制列（窄螢幕上控制列幾乎與圖同寬）。 */
const REPLAY_BAR = 122;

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
  const top = `${view.plot.bottom - GAP}px`;
  return (
    <IconButton
      class="nav-latest"
      label="回到最新"
      hint="回到最新（End）"
      style={{ right: `${view.plot.right + 12}px`, top: services.chart.replay.date.value === null ? top : `min(${top}, calc(100% - ${REPLAY_BAR}px))` }}
      onClick={() => port.scrollToLatest(!window.matchMedia("(prefers-reduced-motion: reduce)").matches)}
    >
      <ChevronsRight {...ICON} />
    </IconButton>
  );
}
