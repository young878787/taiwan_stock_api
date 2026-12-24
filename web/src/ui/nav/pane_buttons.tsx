/** 副圖右上角的按鈕：上下移、收合、最大化、移除。指標與籌碼副圖共用。 */
import { ArrowDown, ArrowUp, ChevronsDownUp, ChevronsUpDown, Maximize2, Minimize2, X } from "lucide-preact";
import { useEffect, useRef, useState } from "preact/hooks";

import type { PaneView } from "../../chart";
import { IconButton } from "../common/icon_button";
import type { Services } from "../services";
import { neighbours, paneSize, resizePane, samePane, swapPanes, type SubKey } from "./pane_edit";
import { useViewState } from "./use_view";

const SMALL = { size: 14, strokeWidth: 1.75, "aria-hidden": true } as const;

export function PaneButtons({ services, pane, name }: { services: Services; pane: PaneView; name: string }) {
  const { layouts, chart } = services;
  const port = chart.port.value;
  const layout = layouts.current.value;
  const view = useViewState(services);
  const root = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  const { key, top, height } = pane;

  // 滑鼠事件由函式庫的畫布接走，只能在外層看位置
  useEffect(() => {
    const area = root.current?.parentElement;
    if (!area) return;
    const update = (event: PointerEvent) => {
      const y = event.clientY - area.getBoundingClientRect().top;
      setNear(y >= top && y < top + height);
    };
    // 觸控沒有滑過：點到哪個副圖就顯示那一組，手指離開後留著
    const onMove = (event: PointerEvent) => event.pointerType !== "touch" && update(event);
    const onUp = (event: PointerEvent) => event.pointerType === "touch" && update(event);
    const onLeave = (event: PointerEvent) => event.pointerType !== "touch" && setNear(false);
    area.addEventListener("pointermove", onMove);
    area.addEventListener("pointerup", onUp);
    area.addEventListener("pointerleave", onLeave);
    return () => {
      area.removeEventListener("pointermove", onMove);
      area.removeEventListener("pointerup", onUp);
      area.removeEventListener("pointerleave", onLeave);
    };
  }, [top, height, view === null]);

  if (!port || !layout || !view?.plot || height <= 0) return null;
  const maximized = samePane(view.maximized, key);
  const collapsed = (paneSize(layout, key).collapsed ?? false) && !maximized;
  const { up, down } = neighbours(chart.legend.value.panes, key);
  const move = (other: SubKey | null) => other && layouts.update(swapPanes(layout, key, other));
  const remove = () => {
    if (key.kind === "chips") return services.removals.chips(key.chips, name);
    const item = layout.indicators[key.index];
    if (item) services.removals.indicator(item, key.index, name);
  };
  const box = { top: `${top}px`, height: `${height}px` };
  return (
    <>
      {/* 收合後函式庫仍會把線壓扁畫出來，蓋掉只留圖例那一行 */}
      {collapsed && <div class="nav-fold" style={box} />}
      <div
        ref={root}
        class={near ? "nav-pane near" : "nav-pane"}
        role="group"
        aria-label={`${name} 副圖`}
        style={{ top: `${top + (collapsed ? 2 : 4)}px`, right: `${view.plot.right + 6}px` }}
      >
        {!maximized && (
          <>
            <IconButton label={`上移 ${name}`} disabled={!up} onClick={() => move(up)}>
              <ArrowUp {...SMALL} />
            </IconButton>
            <IconButton label={`下移 ${name}`} disabled={!down} onClick={() => move(down)}>
              <ArrowDown {...SMALL} />
            </IconButton>
            <IconButton
              label={`${collapsed ? "展開" : "收合"} ${name}`}
              hint={`${collapsed ? "展開" : "收合"} ${name}（Ctrl＋雙擊）`}
              onClick={() => layouts.update(resizePane(layout, key, { collapsed: !collapsed }))}
            >
              {collapsed ? <ChevronsUpDown {...SMALL} /> : <ChevronsDownUp {...SMALL} />}
            </IconButton>
          </>
        )}
        <IconButton
          label={maximized ? "還原" : `最大化 ${name}`}
          hint={maximized ? "還原（Esc）" : `最大化 ${name}（雙擊）`}
          onClick={() => port.setPaneState(key, maximized ? "normal" : "maximized")}
        >
          {maximized ? <Minimize2 {...SMALL} /> : <Maximize2 {...SMALL} />}
        </IconButton>
        <IconButton label={`移除 ${name}`} onClick={remove}>
          <X {...SMALL} />
        </IconButton>
      </div>
    </>
  );
}
