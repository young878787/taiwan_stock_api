/**
 * 圖表導覽與副圖：把水平導覽、價格軸、副圖三塊接到圖表上，並處理滾輪、雙擊、拖分隔線與十字線的停留。
 */
import type { ChartPort, PaneKey, PaneSize, ViewState } from "../../port";
import { CANDLE, type ChartHost } from "../host";
import { createPriceAxis } from "./axis";
import { createNavigator, type Navigator } from "./navigate";
import { createPanes, keyText } from "./panes";

export type ViewportPort = Pick<
  ChartPort,
  | "scrollBars"
  | "zoomBy"
  | "scrollToLatest"
  | "scrollToEarliest"
  | "goToDate"
  | "showBetween"
  | "resetView"
  | "setAutoScale"
  | "setInvertScale"
  | "setPaneState"
  | "getViewState"
  | "onViewState"
  | "onPaneResize"
  | "onPaneActivate"
>;

export interface ViewportLayer {
  port: ViewportPort;
  /** 掛載後呼叫；回傳卸載函式。 */
  attach(): () => void;
  /** 指標、籌碼的清單套用後呼叫：還原各副圖的高度、收合與順序。 */
  syncPanes(sizes: readonly { key: PaneKey; size: PaneSize }[]): void;
  /** 價格軸重建（切換座標）或資料重載（回到自動縮放）之後呼叫：重新套用反轉並更新狀態。 */
  axisRebuilt(): void;
}

/** 滾輪以「行」計的瀏覽器：一行換算的像素。 */
const WHEEL_LINE = 40;
const X_AXIS = "x_axis_pane";

type Resize = (key: PaneKey, height: number) => void;
type Activate = (key: PaneKey, collapse: boolean) => void;

const subscribe = <T>(set: Set<T>, listener: T) => {
  set.add(listener);
  return () => void set.delete(listener);
};

export const createViewport = (host: ChartHost): ViewportLayer => {
  const axis = createPriceAxis(host);
  const listeners = { state: new Set<() => void>(), resize: new Set<Resize>(), activate: new Set<Activate>() };
  let navigator: Navigator | null = null;
  /** 十字線：滑鼠所在的 x，或跳到日期後停住的那天（存日期：補上歷史後第幾根會變）。 */
  let hoverX: number | null = null;
  let pinned: string | null = null;
  let shownIndex: number | null = null;
  let announced = "";
  let frame = 0;

  const chart = () => host.view()?.chart ?? null;
  const xOf = (dataIndex: number): number | null =>
    (chart()?.convertToPixel({ dataIndex }, { paneId: CANDLE }) as { x?: number } | undefined)?.x ?? null;

  /** 最大化的那一塊；沒有時為主圖。 */
  const paneIdOnTop = (): string => {
    const key = panes.maximized();
    return (key && host.panes().find((entry) => keyText(entry.key) === keyText(key))?.paneId) ?? CANDLE;
  };

  const getViewState = (): ViewState => {
    const target = chart();
    const count = host.bars().length;
    const last = count > 0 ? xOf(count - 1) : null;
    const main = target?.getSize(CANDLE, "main");
    const pane = target?.getSize(paneIdOnTop());
    const width = main?.width ?? 0;
    return {
      atLatest: last === null || (last >= 0 && last <= width),
      autoScale: axis.isAuto(),
      maximized: panes.maximized(),
      ...(main && pane && { plot: { right: pane.width - main.left - width, bottom: pane.top + pane.height } }),
    };
  };

  const indexAt = (x: number): number | null =>
    (chart()?.convertFromPixel([{ x }], { paneId: CANDLE }) as { dataIndex?: number }[] | undefined)?.[0]?.dataIndex ?? null;

  /** 圖在十字線底下移動後，圖例要換成現在那一根。 */
  const followCrosshair = (force: boolean): void => {
    const target = chart();
    if (!target) return;
    if (pinned !== null) {
      const index = host.timeline().indexOf(pinned);
      const x = xOf(index);
      const paneId = paneIdOnTop();
      if (x === null || x < 0 || x > (target.getSize(CANDLE, "main")?.width ?? 0)) return unpin();
      target.executeAction("onCrosshairChange", { x, y: (target.getSize(paneId)?.height ?? 0) / 2, paneId });
      if (force || shownIndex !== index) host.emitCrosshair((shownIndex = index));
      return;
    }
    if (hoverX === null) return;
    const index = indexAt(hoverX);
    if (force || index !== shownIndex) host.emitCrosshair((shownIndex = index));
  };
  function unpin(): void {
    pinned = null;
    shownIndex = null;
    // 不給位置＝收起十字線（型別沒有寫出可省略，執行時允許）
    chart()?.executeAction("onCrosshairChange", {});
    host.emitCrosshair(null);
  }

  const refresh = (): void => {
    frame = 0;
    if (!host.view()) return;
    followCrosshair(false);
    const next = JSON.stringify(getViewState());
    if (next === announced) return;
    announced = next;
    listeners.state.forEach((l) => l());
  };
  /** 同一影格內的多次變動合成一次。 */
  const schedule = (): void => {
    frame ||= requestAnimationFrame(refresh);
  };
  const afterLayout = (): void =>
    // 函式庫在微任務裡排版，之後才量得到新的位置；圖例預設換成最後一根，十字線還在時換回來
    void Promise.resolve().then(() => {
      if (!host.view()) return;
      host.emitLayout();
      followCrosshair(true);
      schedule();
    });
  const panes = createPanes(host, afterLayout);

  const navigate = (move: (navigator: Navigator) => void): void => {
    if (!navigator) return;
    move(navigator);
    schedule();
  };

  const attach = (): (() => void) => {
    const view = host.view();
    if (!view) return () => {};
    const { chart: target, container } = view;
    const mover = createNavigator(host);
    navigator = mover;
    let dragging = false;
    // 函式庫的快捷鍵掛在整個文件上，在回測頁、輸入框外也會作用；一律改用 ui/nav/keys.ts
    target.setHotkey({ enabled: false });
    panes.reset();
    axis.apply();

    const onCrosshair = (data?: unknown): void => {
      hoverX = (data as { x?: number } | undefined)?.x ?? null;
      shownIndex = hoverX === null ? null : indexAt(hoverX);
    };
    const onPaneDrag = (): void => void (dragging = true);
    target.subscribeAction("onCrosshairChange", onCrosshair);
    target.subscribeAction("onPaneDrag", onPaneDrag);
    for (const type of ["onScroll", "onZoom", "onVisibleRangeChange"] as const) target.subscribeAction(type, schedule);

    const onWheel = (event: WheelEvent): void => {
      mover.cancel();
      schedule();
      // Ctrl＋滾輪（含觸控板捏合）由函式庫以游標為中心縮放，這裡只擋下瀏覽器的整頁縮放
      if (event.ctrlKey) return event.preventDefault();
      if (!event.shiftKey) return;
      event.preventDefault();
      event.stopPropagation();
      const delta = event.deltaX || event.deltaY;
      mover.scrollBy(-delta * (event.deltaMode === WheelEvent.DOM_DELTA_LINE ? WHEEL_LINE : 1));
    };
    /** 對話框關閉後瀏覽器會補送一次位移為 0 的 mousemove，不算滑鼠移動。 */
    const onMove = (event: MouseEvent): void => {
      if (event.buttons !== 0) schedule();
      if (pinned === null) return;
      if (event.movementX === 0 && event.movementY === 0) event.stopPropagation();
      else pinned = null;
    };
    const onDown = (): void => {
      mover.cancel();
      schedule();
    };
    const onLeave = (): void => void (hoverX = null);
    const onUp = (): void => {
      schedule();
      if (!dragging) return;
      dragging = false;
      // 最後一次拖動的排版還在微任務裡
      requestAnimationFrame(() => {
        if (!host.view()) return;
        for (const { key, height } of panes.dragged()) listeners.resize.forEach((l) => l(key, height));
      });
    };
    const onDouble = (event: MouseEvent): void => {
      schedule();
      // 已被線條、畫線、選重播起點處理
      if (event.defaultPrevented || event.button !== 0) return;
      const node = event.target as Node;
      if (target.getDom(X_AXIS, "main")?.contains(node)) return mover.reset();
      const key = panes.at(node);
      if (key) listeners.activate.forEach((l) => l(key, event.ctrlKey || event.metaKey));
    };

    const lifetime = new AbortController();
    const { signal } = lifetime;
    const capture = { capture: true, signal };
    container.addEventListener("wheel", onWheel, { ...capture, passive: false });
    container.addEventListener("mousemove", onMove, capture);
    container.addEventListener("touchmove", schedule, { ...capture, passive: true });
    container.addEventListener("pointerdown", onDown, capture);
    container.addEventListener("dblclick", onDouble, capture);
    container.addEventListener("mouseleave", onLeave, { signal });
    for (const type of ["pointerup", "pointercancel", "touchend"] as const) window.addEventListener(type, onUp, capture);

    let height = container.clientHeight;
    const observer = new ResizeObserver(() => {
      schedule();
      if (container.clientHeight === 0 || container.clientHeight === height) return;
      height = container.clientHeight;
      panes.refit();
    });
    observer.observe(container);
    return () => {
      lifetime.abort();
      observer.disconnect();
      mover.cancel();
      cancelAnimationFrame(frame);
      frame = 0;
      navigator = null;
      pinned = null;
      hoverX = null;
    };
  };

  return {
    port: {
      scrollBars: (count) => navigate((n) => n.scrollBars(count)),
      zoomBy: (factor) => navigate((n) => n.zoomBy(factor)),
      scrollToLatest: (animate) => navigate((n) => n.toLatest(animate)),
      scrollToEarliest: () => navigate((n) => n.toEarliest()),
      goToDate(date) {
        const index = navigator?.center(date, (at) => {
          pinned = host.bars()[at]?.date ?? null;
          followCrosshair(true);
        });
        schedule();
        const bar = index === undefined || index === null ? undefined : host.bars()[index];
        return bar ? { date: bar.date } : null;
      },
      showBetween(from, to) {
        schedule();
        return navigator?.between(from, to) ?? null;
      },
      resetView() {
        axis.setAuto(true);
        navigate((n) => n.reset());
      },
      setAutoScale() {
        axis.setAuto();
        schedule();
      },
      setInvertScale(on) {
        axis.setInvert(on);
        schedule();
      },
      setPaneState: panes.setState,
      getViewState,
      onViewState: (listener) => subscribe(listeners.state, listener),
      onPaneResize: (listener) => subscribe(listeners.resize, listener),
      onPaneActivate: (listener) => subscribe(listeners.activate, listener),
    },
    attach,
    syncPanes(sizes) {
      panes.sync(sizes);
      axis.apply();
      schedule();
    },
    axisRebuilt() {
      axis.apply();
      schedule();
    },
  };
};
