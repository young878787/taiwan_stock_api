/**
 * 進出場標記 ↔ overlay。與線條分屬不同的 overlay 群組，各自整批重畫、互不清除；
 * 標記唯讀（鎖定、不接收事件），不進線條存檔。
 */
import type { Chart, OverlayCreate } from "klinecharts";

import type { AnchorContext } from "../model/drawing/drawings";
import { placeMarkers, type PlacedMarker } from "../model/markers";
import type { ChartBar, ChartMarker, MarkerView, ThemeName } from "../port";
import { MARKER_OVERLAY, registerOverlays, type MarkerData } from "./overlays";
import { PALETTES } from "./theme";

const GROUP = "ks_markers";
const CANDLE = "candle_pane";

export interface MarkerLayerHooks {
  /** 沒有 K 棒時為 null。 */
  context(): AnchorContext | null;
  bars(): readonly ChartBar[];
  theme(): ThemeName;
}

export function createMarkerLayer(chart: Chart, hooks: MarkerLayerHooks) {
  registerOverlays();
  let markers: readonly ChartMarker[] = [];
  let placed: PlacedMarker[] = [];

  const sync = (): void => {
    chart.removeOverlay({ groupId: GROUP });
    const ctx = hooks.context();
    placed = ctx ? placeMarkers(markers, ctx, hooks.bars()) : [];
    const palette = PALETTES[hooks.theme()];
    placed.forEach(({ marker, dataIndex, anchor }, i) => {
      const entry = marker.kind === "entry";
      // 台股慣例：買紅、賣綠
      const extendData: MarkerData = { kind: marker.kind, text: entry ? "買" : "賣", color: entry ? palette.up : palette.down };
      chart.createOverlay({
        name: MARKER_OVERLAY,
        id: `${GROUP}_${i}`,
        groupId: GROUP,
        points: [{ dataIndex, value: anchor }],
        lock: true,
        extendData,
      } as OverlayCreate);
    });
  };

  return {
    sync,
    set(next: readonly ChartMarker[]): void {
      markers = next;
      sync();
    },
    views(): MarkerView[] {
      return placed.map(({ marker, dataIndex, value, anchor }) => {
        const pixel = chart.convertToPixel({ dataIndex, value: anchor }, { paneId: CANDLE, absolute: true }) as {
          x?: number;
          y?: number;
        };
        return { ...marker, barIndex: dataIndex, displayPrice: value, x: pixel.x ?? null, y: pixel.y ?? null };
      });
    },
  };
}
