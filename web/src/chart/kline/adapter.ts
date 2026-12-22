/** `ChartPort` 的 klinecharts 實作。函式庫型別不得流出本資料夾。 */
import { dispose, init, registerLocale, type Chart, type Crosshair, type DeepPartial, type KLineData, type Styles } from "klinecharts";

import type { BarColumns, DrawingSet } from "../../data";
import { thousands } from "../model/position";
import { barTimestamp, buildBars } from "../model/series";
import { createTimeline, type Timeline } from "../model/timeline";
import type {
  AdjustView,
  ChartBar,
  ChartError,
  ChartIndicator,
  ChartInterval,
  ChartMarker,
  ChartPort,
  CrosshairInfo,
  DrawingTool,
  DrawingView,
  SeriesMeta,
  ThemeName,
  Unsubscribe,
} from "../port";
import { createDrawingLayer } from "./drawing_layer";
import { createIndicatorLayer } from "./indicator_layer";
import { createMarkerLayer } from "./marker_layer";
import { chartStyles, PALETTES } from "./theme";

const CANDLE = "candle_pane";
const PERIODS = { "1d": "day", "1w": "week", "1mo": "month" } as const;
const LOCALE = "zh-TW";

let localeRegistered = false;
function registerZhTw(): void {
  if (localeRegistered) return;
  localeRegistered = true;
  registerLocale(LOCALE, {
    time: "時間：",
    open: "開：",
    high: "高：",
    low: "低：",
    close: "收：",
    volume: "量：",
    turnover: "額：",
    change: "漲跌：",
    second: "秒",
    minute: "分",
    hour: "小時",
    day: "日",
    week: "週",
    month: "月",
    year: "年",
  });
}

type Data = KLineData & { bar: ChartBar };

const toData = (bar: ChartBar): Data => ({
  timestamp: barTimestamp(bar.date),
  open: bar.open,
  high: bar.high,
  low: bar.low,
  close: bar.close,
  // 缺值不放欄位；指標計算會明確報錯，不當成 0
  ...(Number.isFinite(bar.volumeShares) && { volume: bar.volumeShares }),
  ...(Number.isFinite(bar.turnoverTwd) && { turnover: bar.turnoverTwd }),
  bar,
});

/** K 棒提示列：開高低收與張數。 */
const tooltipStyles: DeepPartial<Styles> = {
  candle: {
    tooltip: {
      legend: {
        template: ({ current }) => {
          const bar = (current as Data | null)?.bar;
          if (!bar) return [];
          const price = (v: number) => v.toFixed(2);
          const lots = Number.isFinite(bar.volumeShares) ? thousands(bar.volumeShares / 1000) : "—";
          return [
            { title: "", value: bar.date },
            { title: "開 ", value: price(bar.open) },
            { title: "高 ", value: price(bar.high) },
            { title: "低 ", value: price(bar.low) },
            { title: "收 ", value: price(bar.close) },
            { title: "量(張) ", value: bar.provisional ? `${lots}（暫）` : lots },
          ];
        },
      },
    },
  },
};

interface Listeners {
  change: Set<(drawings: DrawingSet) => void>;
  select: Set<(id: string | null) => void>;
  tool: Set<(tool: DrawingTool | null) => void>;
  crosshair: Set<(info: CrosshairInfo | null) => void>;
  error: Set<(error: ChartError) => void>;
}

const subscribe = <T>(set: Set<T>, listener: T): Unsubscribe => {
  set.add(listener);
  return () => set.delete(listener);
};

export function createChartPort(options: { theme?: ThemeName } = {}): ChartPort {
  let theme: ThemeName = options.theme ?? "light";
  let interval: ChartInterval = "1d";
  let adjust: AdjustView = "none";
  let columns: BarColumns | null = null;
  let meta: SeriesMeta | null = null;
  let bars: ChartBar[] = [];
  let timeline: Timeline = createTimeline([], interval);
  let indicators: readonly ChartIndicator[] = [];
  let updatedAt: string | undefined;
  /** 尚未掛載時先收著的線條。 */
  let parked: DrawingSet["items"] = [];
  let markers: readonly ChartMarker[] = [];

  let view: {
    chart: Chart;
    container: HTMLElement;
    drawings: ReturnType<typeof createDrawingLayer>;
    indicators: ReturnType<typeof createIndicatorLayer>;
    markers: ReturnType<typeof createMarkerLayer>;
    onLeave: () => void;
    /** 掛載前容器自己的底色，卸載時還原。 */
    background: string;
  } | null = null;

  const listeners: Listeners = { change: new Set(), select: new Set(), tool: new Set(), crosshair: new Set(), error: new Set() };
  const onError = (error: ChartError) => listeners.error.forEach((l) => l(error));

  const items = () => view?.drawings.items() ?? parked;
  const anchorContext = () =>
    meta && bars.length > 0
      ? { timeline, interval, adjust, events: meta.adjust_events, tickRule: meta.tick_rule }
      : null;

  const getDrawings = (): DrawingSet | null =>
    meta && {
      schema_version: 1,
      symbol: meta.symbol,
      interval: "1d",
      ...(updatedAt !== undefined && { updated_at: updatedAt }),
      items: [...items()],
    };

  const emitChange = () => {
    updatedAt = new Date().toISOString();
    const drawings = getDrawings();
    if (drawings) listeners.change.forEach((l) => l(drawings));
  };

  const rebuild = () => {
    try {
      bars = columns && meta ? buildBars(columns, meta, adjust, interval) : [];
    } catch (error) {
      bars = [];
      onError({ code: "series", message: error instanceof Error ? error.message : String(error), cause: error });
    }
    timeline = createTimeline(
      bars.map((b) => b.date),
      interval,
    );
  };

  const xOf = (chart: Chart, dataIndex: number): number | null => {
    const point = chart.convertToPixel({ dataIndex }, { paneId: CANDLE }) as { x?: number };
    return point.x ?? null;
  };

  /** 重新餵資料給圖表。keep 時讓可見範圍右端那根留在原本的像素位置。 */
  const reload = (keep: boolean, previous: ChartBar[]) => {
    if (!view) return;
    const { chart, drawings } = view;
    const last = Math.min(chart.getVisibleRange().to, previous.length) - 1;
    const reference = keep ? previous[last] : undefined;
    const before = reference ? xOf(chart, last) : null;

    const symbolChanged = meta !== null && chart.getSymbol()?.ticker !== meta.symbol;
    const periodChanged = chart.getPeriod()?.type !== PERIODS[interval];
    if (periodChanged) chart.setPeriod({ type: PERIODS[interval], span: 1 });
    if (meta && symbolChanged) chart.setSymbol({ ticker: meta.symbol, pricePrecision: 2, volumePrecision: 0 });
    if (!periodChanged && !symbolChanged) chart.resetData();

    if (reference && before !== null) {
      const after = xOf(chart, timeline.indexOf(reference.date));
      if (after !== null) chart.scrollByDistance(before - after);
    }
    drawings.sync();
    view.markers.sync();
  };

  const change = (keep: boolean, mutate: () => void) => {
    const previous = bars;
    mutate();
    rebuild();
    reload(keep, previous);
  };

  const crosshairAt = (chart: Chart, x: number | undefined): CrosshairInfo | null => {
    if (x === undefined || !view) return null;
    const [point] = chart.convertFromPixel([{ x }], { paneId: CANDLE }) as { dataIndex?: number }[];
    const index = point?.dataIndex;
    const bar = index === undefined ? undefined : bars[index];
    return bar && index !== undefined ? { bar, indicators: view.indicators.valuesAt(index) } : null;
  };

  return {
    mount(container) {
      if (view) return;
      registerZhTw();
      const chart = init(container, {
        locale: LOCALE,
        timezone: "UTC",
        styles: chartStyles(theme),
        formatter: {
          formatDate: ({ timestamp, template }) => {
            const [year, month, day] = timeline.dateOfTimestamp(timestamp).split("-") as [string, string, string];
            if (!/YYYY|MM|DD/.test(template)) return `${month}-${day}`;
            return template.replace("YYYY", year).replace("MM", month).replace("DD", day).replace(/\s*HH:mm(:ss)?/, "");
          },
        },
      });
      if (!chart) {
        onError({ code: "mount", message: "圖表初始化失敗" });
        return;
      }
      chart.setStyles(tooltipStyles);

      const drawings = createDrawingLayer(chart, {
        context: anchorContext,
        theme: () => theme,
        onChange: emitChange,
        onSelect: (id) => listeners.select.forEach((l) => l(id)),
        onTool: (tool) => listeners.tool.forEach((l) => l(tool)),
        onError,
      });
      const onLeave = () => listeners.crosshair.forEach((l) => l(null));
      const { background } = container.style;
      container.style.backgroundColor = PALETTES[theme].background;
      view = {
        chart,
        container,
        drawings,
        indicators: createIndicatorLayer(chart, () => theme, onError),
        markers: createMarkerLayer(chart, { context: anchorContext, bars: () => bars, theme: () => theme }),
        onLeave,
        background,
      };
      container.addEventListener("mouseleave", onLeave);
      chart.subscribeAction("onCrosshairChange", (data) => {
        if (listeners.crosshair.size === 0) return;
        const info = crosshairAt(chart, (data as Crosshair | undefined)?.x);
        listeners.crosshair.forEach((l) => l(info));
      });

      chart.setPeriod({ type: PERIODS[interval], span: 1 });
      if (meta) chart.setSymbol({ ticker: meta.symbol, pricePrecision: 2, volumePrecision: 0 });
      chart.setDataLoader({
        getBars: ({ type, callback }) => callback(type === "init" ? bars.map(toData) : [], false),
      });
      view.indicators.set(indicators);
      drawings.setItems(parked);
      view.markers.set(markers);
    },

    unmount() {
      if (!view) return;
      parked = [...view.drawings.items()];
      view.drawings.cancel();
      view.container.removeEventListener("mouseleave", view.onLeave);
      view.container.style.background = view.background;
      dispose(view.chart);
      view = null;
    },

    resize: () => view?.chart.resize(),

    setTheme(next) {
      theme = next;
      if (!view) return;
      view.container.style.backgroundColor = PALETTES[theme].background;
      view.chart.setStyles(chartStyles(theme));
      view.indicators.refresh();
      view.drawings.sync();
      view.markers.sync();
    },

    setSeries(nextColumns, nextMeta) {
      const sameSymbol = meta?.symbol === nextMeta.symbol;
      if (!sameSymbol) {
        updatedAt = undefined;
        parked = [];
        markers = [];
        view?.markers.set(markers);
        view?.drawings.cancel();
        view?.drawings.setItems([]);
      }
      change(sameSymbol, () => {
        columns = nextColumns;
        meta = nextMeta;
      });
    },

    setInterval(next) {
      if (next === interval) return;
      view?.drawings.cancel();
      change(true, () => (interval = next));
    },

    setAdjust(next) {
      if (next === adjust) return;
      view?.drawings.cancel();
      change(true, () => (adjust = next));
    },

    setIndicators(next) {
      indicators = next;
      view?.indicators.set(next);
    },

    getBars: () => bars,

    getViewport() {
      if (!view || bars.length === 0) return null;
      const { chart } = view;
      const range = chart.getVisibleRange();
      const from = bars[Math.max(0, range.from)];
      const to = bars[Math.min(bars.length, range.to) - 1];
      const lastBarX = xOf(chart, bars.length - 1);
      if (!from || !to || lastBarX === null) return null;
      return { from: from.date, to: to.date, barWidth: chart.getBarSpace().bar, lastBarX };
    },

    startDrawing: (tool, drawingOptions) => view?.drawings.start(tool, drawingOptions),
    cancelDrawing: () => view?.drawings.cancel(),
    activeTool: () => view?.drawings.activeTool() ?? null,
    removeDrawing: (id) => view?.drawings.remove(id) ?? false,
    selectDrawing: (id) => view?.drawings.select(id),
    selectedDrawing: () => view?.drawings.selected() ?? null,
    updateDrawing: (id, patch) => view?.drawings.patch(id, patch) ?? false,
    getDrawings,

    setDrawings(set) {
      if (set.symbol !== meta?.symbol) {
        onError({ code: "drawing", message: `線條屬於 ${set.symbol}，目前顯示的是 ${meta?.symbol ?? "（無）"}` });
        return;
      }
      updatedAt = set.updated_at;
      if (view) view.drawings.setItems(set.items);
      else parked = [...set.items];
    },

    getDrawingViews(): DrawingView[] {
      if (!view) return [];
      const { chart, drawings } = view;
      const selected = drawings.selected();
      return drawings.items().map((item) => {
        const placed = drawings.placed(item);
        return {
          id: item.id,
          tool: item.tool,
          selected: item.id === selected,
          anchors: placed.map((point, i) => {
            const pixel = chart.convertToPixel(point, { paneId: CANDLE, absolute: true }) as { x?: number; y?: number };
            const anchor = item.points[i] as DrawingSet["items"][number]["points"][number];
            return {
              time: anchor.time,
              priceRaw: anchor.price_raw,
              displayPrice: point.value,
              barIndex: point.dataIndex,
              x: pixel.x ?? null,
              y: pixel.y ?? null,
            };
          }),
        };
      });
    },

    getPositionSummary: (id) => view?.drawings.summary(id) ?? null,

    setMarkers(next) {
      markers = next;
      view?.markers.set(next);
    },
    getMarkerViews: () => view?.markers.views() ?? [],

    onDrawingsChange: (listener) => subscribe(listeners.change, listener),
    onSelectionChange: (listener) => subscribe(listeners.select, listener),
    onToolChange: (listener) => subscribe(listeners.tool, listener),
    onCrosshair: (listener) => subscribe(listeners.crosshair, listener),
    onError: (listener) => subscribe(listeners.error, listener),
  };
}
