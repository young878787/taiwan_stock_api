/**
 * 進出場標記 ↔ overlay。與線條分屬不同的 overlay 群組，各自整批重畫、互不清除；
 * 標記唯讀（鎖定、不接收事件），不進線條存檔。
 */
import { registerOverlay, type Chart, type OverlayCreate, type OverlayTemplate } from "klinecharts";

import type { AnchorContext } from "../model/drawing/drawings";
import { markerGaps, markerText, placeMarkers, type PlacedMarker } from "../model/markers";
import type { ChartBar, ChartMarker, MarkerView, ThemeName } from "../port";
import { FONT_FAMILY, PALETTES } from "./theme";

const GROUP = "ks_markers";
const CANDLE = "candle_pane";
const MARKER_OVERLAY = "ks_marker";

interface MarkerData {
  marker: ChartMarker;
  /** 和同側最近的標記相距幾根。 */
  gap: number;
  color: string;
}

/** 買點標在錨點下方、賣點標在上方（價格軸反轉時對調，才不會蓋住 K 棒）；不接收事件，才不會擋住繪圖。 */
const marker: OverlayTemplate<MarkerData> = {
  name: MARKER_OVERLAY,
  totalStep: 2,
  needDefaultPointFigure: false,
  createPointFigures: ({ chart, overlay, coordinates, yAxis }) => {
    const at = coordinates[0];
    if (!at) return [];
    const { marker, gap, color } = overlay.extendData;
    const text = markerText(marker, gap * chart.getBarSpace().bar);
    const side = (marker.kind === "entry") !== (yAxis?.reverse ?? false) ? 1 : -1;
    const tip = { x: at.x, y: at.y + 4 * side };
    return [
      {
        type: "polygon",
        attrs: { coordinates: [tip, { x: at.x - 5, y: at.y + 13 * side }, { x: at.x + 5, y: at.y + 13 * side }] },
        styles: { style: "fill", color },
        ignoreEvent: true,
      },
      ...(text
        ? [
            {
              type: "text",
              attrs: { x: at.x, y: at.y + 15 * side, text, align: "center", baseline: side > 0 ? "top" : "bottom" },
              styles: { color: "#ffffff", family: FONT_FAMILY, backgroundColor: color, borderSize: 0, paddingLeft: 3, paddingRight: 3, paddingTop: 2 },
              ignoreEvent: true,
            },
          ]
        : []),
    ];
  },
};

let registered = false;
function registerMarker(): void {
  if (registered) return;
  registered = true;
  registerOverlay(marker);
}

export interface MarkerLayerHooks {
  /** 沒有 K 棒時為 null。 */
  context(): AnchorContext | null;
  bars(): readonly ChartBar[];
  theme(): ThemeName;
}

export function createMarkerLayer(chart: Chart, hooks: MarkerLayerHooks) {
  registerMarker();
  let markers: readonly ChartMarker[] = [];
  let placed: PlacedMarker[] = [];

  const sync = (): void => {
    chart.removeOverlay({ groupId: GROUP });
    const ctx = hooks.context();
    placed = ctx ? placeMarkers(markers, ctx, hooks.bars()) : [];
    const palette = PALETTES[hooks.theme()];
    const gaps = markerGaps(placed);
    placed.forEach(({ marker, dataIndex, anchor }, i) => {
      // 台股慣例：買紅、賣綠
      const color = marker.kind === "entry" ? palette.up : palette.down;
      const extendData: MarkerData = { marker, gap: gaps[i] as number, color };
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
