/**
 * 線條的畫布：整組線條只用一個 overlay，在它的繪製回呼裡自己畫。
 * 函式庫的 overlay 事件（命中 ±2px、點兩下才成立、拖動取整）不合用，互動見 drawing_input.ts。
 */
import { registerFigure, registerOverlay, type Chart, type OverlayCreate, type OverlayFigure } from "klinecharts";

import type { DrawingItem } from "../../data";
import type { DisplayPoint } from "../model/drawing/drawings";
import { createFrame, type Frame } from "../model/drawing/geometry";
import { timeText } from "../model/intraday";
import type { PriceScale } from "../port";
import { priceText, styleOf, type SceneData } from "./overlays/common";
import { paintHandles, paintShape, textWidth } from "./overlays/paint";
import { buildScene } from "./overlays/scene";
import type { Scene } from "./overlays/shapes";

export const CANDLE = "candle_pane";
const OVERLAY = "ks_drawings";
const FIGURE = "ks_paint";
const AXIS_FONT = 11;

type Paint = (ctx: CanvasRenderingContext2D) => void;

export interface DrawnItem {
  item: DrawingItem;
  points: readonly DisplayPoint[];
}

export interface CanvasSource {
  /** 由下到上；含進行中的線。 */
  drawn(): readonly DrawnItem[];
  data(): SceneData | null;
  scale(): PriceScale;
  /** 要顯示把手的線（選取、滑過）。 */
  active(id: string): "selected" | "hovered" | null;
  locked(item: DrawingItem): boolean;
}

/** 主圖、價格軸、時間軸各自的繪製函式；每張圖表不同，經 extendData 傳入。 */
interface Painters {
  main: Paint;
  prices: (ctx: CanvasRenderingContext2D, width: number) => void;
  dates: Paint;
}

const figure = (paint: Paint): OverlayFigure => ({ type: FIGURE, attrs: { paint }, ignoreEvent: true });

let registered = false;
/** 圖形只負責呼叫傳入的繪製函式；命中一律為否，函式庫不會攔走事件。 */
function register(): void {
  if (registered) return;
  registered = true;
  registerFigure<{ paint: Paint }>({ name: FIGURE, checkEventOn: () => false, draw: (ctx, { paint }) => paint(ctx) });
  registerOverlay<Painters>({
    name: OVERLAY,
    totalStep: 1,
    createPointFigures: ({ overlay }) => figure(overlay.extendData.main),
    createYAxisFigures: ({ overlay, bounding }) => figure((ctx) => overlay.extendData.prices(ctx, bounding.width)),
    createXAxisFigures: ({ overlay }) => figure(overlay.extendData.dates),
  });
}

export function createDrawingCanvas(chart: Chart, source: CanvasSource) {
  register();
  /** 上次建好的圖形；座標沒變且線條沒換就沿用。 */
  let scenes = new Map<DrawnItem, Scene>();
  let frameKey = "";
  let frame: Frame | null = null;

  /** 由函式庫目前的座標軸推得換算；它的 convertToPixel 會取整，拖動時會累積誤差。 */
  const readFrame = (): Frame | null => {
    const size = chart.getSize(CANDLE, "main");
    if (!size || size.width <= 0 || size.height <= 0) return null;
    const { x: origin } = chart.convertToPixel({ dataIndex: 0 }, { paneId: CANDLE }) as { x?: number };
    const [top, bottom] = chart.convertFromPixel([{ y: 0 }, { y: size.height }], { paneId: CANDLE }) as { value?: number }[];
    if (origin === undefined || top?.value === undefined || bottom?.value === undefined || top.value === bottom.value) return null;
    const options = {
      width: size.width,
      height: size.height,
      barSpace: chart.getBarSpace().bar,
      origin,
      top: top.value,
      bottom: bottom.value,
      scale: source.scale() === "log" ? ("log" as const) : ("linear" as const),
    };
    const key = Object.values(options).join("|");
    if (key !== frameKey) {
      frameKey = key;
      frame = createFrame(options);
      scenes = new Map();
    }
    return frame;
  };

  /** 目前每條線的圖形，由下到上。 */
  const layout = (): { frame: Frame; drawn: { entry: DrawnItem; scene: Scene }[] } | null => {
    const data = source.data();
    const current = data && readFrame();
    if (!data || !current) return null;
    const next = new Map<DrawnItem, Scene>();
    const drawn = source.drawn().map((entry) => {
      const scene = scenes.get(entry) ?? buildScene(entry.item, entry.points, current, data);
      next.set(entry, scene);
      return { entry, scene };
    });
    scenes = next;
    return { frame: current, drawn };
  };

  const paintMain: Paint = (ctx) => {
    const data = source.data();
    const result = layout();
    if (!data || !result) return;
    const { background } = data.palette;
    const onTop: (() => void)[] = [];
    for (const { entry, scene } of result.drawn) {
      const state = source.active(entry.item.id);
      for (const shape of scene.shapes) paintShape(ctx, shape, state === "hovered" ? 1 : 0, background);
      if (state && !source.locked(entry.item)) {
        const { stroke } = styleOf(entry.item, data.palette);
        onTop.push(() => paintHandles(ctx, scene.handles, stroke.color.slice(0, 7)));
      }
    }
    onTop.forEach((paint) => paint());
  };

  /** 價格軸標籤：水平類線條一直標；其他線選取時標出各錨點。 */
  const paintPrices = (ctx: CanvasRenderingContext2D, width: number): void => {
    const data = source.data();
    const result = layout();
    if (!data || !result) return;
    for (const { entry } of result.drawn) {
      const { tool } = entry.item;
      const always = tool === "horizontal_line" || tool === "horizontal_ray" || tool === "cross_line";
      const freehand = tool === "brush" || tool === "highlighter" || tool === "limit_price" || tool === "vertical_line";
      if (!always && (freehand || source.active(entry.item.id) !== "selected")) continue;
      const { stroke } = styleOf(entry.item, data.palette);
      for (const { value } of entry.points) {
        tag(ctx, { x: 0, y: result.frame.y(value) - 9, width, height: 18 }, priceText(value), stroke.color.slice(0, 7), data.palette.background);
      }
    }
  };

  /** 時間軸標籤：垂直類線條標日期。 */
  const paintDates = (ctx: CanvasRenderingContext2D): void => {
    const data = source.data();
    const result = layout();
    if (!data || !result) return;
    for (const { entry } of result.drawn) {
      const { item, points } = entry;
      const [point] = points;
      if (!point || (item.tool !== "vertical_line" && item.tool !== "cross_line")) continue;
      const text = timeText(data.anchor.timeline.dateAt(point.dataIndex));
      const width = textWidth(text, AXIS_FONT) + 10;
      const { stroke } = styleOf(item, data.palette);
      tag(ctx, { x: result.frame.x(point.dataIndex) - width / 2, y: 1, width, height: 18 }, text, stroke.color.slice(0, 7), data.palette.background);
    }
  };

  const painters: Painters = { main: paintMain, prices: paintPrices, dates: paintDates };

  return {
    /** 掛上 overlay；函式庫清掉資料時它仍在，只需呼叫一次。 */
    mount: () =>
      chart.createOverlay({
        name: OVERLAY,
        id: OVERLAY,
        groupId: OVERLAY,
        points: [{ dataIndex: 0, value: 1 }],
        lock: true,
        extendData: painters,
      } as OverlayCreate),
    /** 下一個影格重畫（函式庫看到 extendData 就會重畫）。 */
    invalidate(): void {
      chart.overrideOverlay({ id: OVERLAY, extendData: painters });
    },
    /** 資料、主題或字型變了：圖形全部重算。 */
    reset(): void {
      scenes = new Map();
      this.invalidate();
    },
    frame: readFrame,
    layout,
    main: (): HTMLElement | null => chart.getDom(CANDLE, "main"),
  };
}

export type DrawingCanvas = ReturnType<typeof createDrawingCanvas>;

function tag(
  ctx: CanvasRenderingContext2D,
  box: { x: number; y: number; width: number; height: number },
  content: string,
  background: string,
  color: string,
): void {
  paintShape(ctx, {
    kind: "text",
    ...box,
    lines: [content],
    size: AXIS_FONT,
    color,
    background,
    center: true,
  });
}
