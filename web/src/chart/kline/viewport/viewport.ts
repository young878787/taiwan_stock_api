/** 圖表導覽與副圖（第二期 W1）。 */
import type { ChartPort, PaneSize, PaneKey } from "../../port";
import type { ChartHost } from "../host";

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
  /** 價格座標切換後軸會重建，反轉要重設。 */
  axisRebuilt(): void;
}

export const createViewport: (host: ChartHost) => ViewportLayer = () => {
  return {
    port: {
      scrollBars: () => {},
      zoomBy: () => {},
      scrollToLatest: () => {},
      scrollToEarliest: () => {},
      goToDate: () => null,
      showBetween: () => null,
      resetView: () => {},
      setAutoScale: () => {},
      setInvertScale: () => {},
      setPaneState: () => {},
      getViewState: () => ({ atLatest: true, autoScale: null, maximized: null }),
      onViewState: () => () => {},
      onPaneResize: () => () => {},
      onPaneActivate: () => () => {},
    },
    attach: () => () => {},
    syncPanes: () => {},
    axisRebuilt: () => {},
  };
};
