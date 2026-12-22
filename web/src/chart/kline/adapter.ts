/** `ChartPort` 的 klinecharts 實作。函式庫型別不得流出本資料夾。 */
import { dispose, init, registerLocale, type Chart, type Crosshair, type DeepPartial, type KLineData, type Styles } from "klinecharts";

import type { BarColumns, DrawingSet } from "../../data";
import { barChange } from "../model/change";
import { thousands } from "../model/drawing/position";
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
  ChartPortOptions,
  ChartType,
  ContextTarget,
  CrosshairInfo,
  DrawingTool,
  DrawingView,
  MagnetMode,
  PriceScale,
  SeriesMeta,
  ThemeName,
  Unsubscribe,
} from "../port";
import { createDrawingLayer } from "./drawing_layer";
import { createIndicatorLayer } from "./indicator_layer";
import { createMarkerLayer } from "./marker_layer";
import { withTitle } from "./snapshot";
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

/** 內建圖例（回測頁與示範頁）：開高低收與張數。 */
const builtinLegend: DeepPartial<Styles> = {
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
const noLegend: DeepPartial<Styles> = {
  candle: { tooltip: { showRule: "none" } },
  indicator: { tooltip: { showRule: "none" } },
};

const Y_AXES = { linear: "normal", log: "logarithm", percent: "percentage" } as const;
/** 最後一根右側留白的像素。 */
const RIGHT_MARGIN = 56;
const BAR_SPACE = { min: 1, max: 100 };

interface Listeners {
  change: Set<(drawings: DrawingSet) => void>;
  select: Set<(id: string | null) => void>;
  tool: Set<(tool: DrawingTool | null) => void>;
  crosshair: Set<(info: CrosshairInfo | null) => void>;
  layout: Set<() => void>;
  activate: Set<(id: string) => void>;
  menu: Set<(target: ContextTarget) => void>;
  error: Set<(error: ChartError) => void>;
}

const subscribe = <T>(set: Set<T>, listener: T): Unsubscribe => {
  set.add(listener);
  return () => set.delete(listener);
};

export function createChartPort(options: ChartPortOptions = {}): ChartPort {
  let theme: ThemeName = options.theme ?? "light";
  let interval: ChartInterval = "1d";
  let adjust: AdjustView = "none";
  let chartType: ChartType = "candle";
  let priceScale: PriceScale = "linear";
  let columns: BarColumns | null = null;
  let meta: SeriesMeta | null = null;
  let bars: ChartBar[] = [];
  let timeline: Timeline = createTimeline([], interval);
  let indicators: readonly ChartIndicator[] = [];
  let updatedAt: string | undefined;
  /** 尚未掛載時先收著的線條。 */
  let parked: DrawingSet["items"] = [];
  let markers: readonly ChartMarker[] = [];
  /** 日 K 原始價（部位走勢、漲跌停價、手繪位置用）；用到才算。 */
  let daily: { bars: ChartBar[]; timeline: Timeline } | null = null;
  /** 繪圖的共通開關：重新掛載後照舊。 */
  let magnet: MagnetMode = "off";
  let continuous = false;
  let drawingsLocked = false;
  let drawingsHidden = false;

  let view: {
    chart: Chart;
    container: HTMLElement;
    drawings: ReturnType<typeof createDrawingLayer>;
    indicators: ReturnType<typeof createIndicatorLayer>;
    markers: ReturnType<typeof createMarkerLayer>;
    dispose: () => void;
    /** 掛載前容器自己的底色，卸載時還原。 */
    background: string;
  } | null = null;

  const listeners: Listeners = {
    change: new Set(),
    select: new Set(),
    tool: new Set(),
    crosshair: new Set(),
    layout: new Set(),
    activate: new Set(),
    menu: new Set(),
    error: new Set(),
  };
  const emitLayout = () => listeners.layout.forEach((l) => l());
  const onError = (error: ChartError) => listeners.error.forEach((l) => l(error));

  const items = () => view?.drawings.items() ?? parked;
  const anchorContext = () =>
    meta && bars.length > 0
      ? { timeline, interval, adjust, events: meta.adjust_events, tickRule: meta.tick_rule }
      : null;
  const dailySeries = () => {
    if (!daily) {
      const days = columns && meta ? buildBars(columns, meta, "none", "1d") : [];
      daily = { bars: days, timeline: createTimeline(days.map((b) => b.date), "1d") };
    }
    return daily;
  };
  const drawingData = () => {
    const anchor = anchorContext();
    if (!anchor) return null;
    const { bars: days, timeline: dailyTimeline } = dailySeries();
    return { anchor: { ...anchor, daily: dailyTimeline }, bars, days, daily: dailyTimeline, palette: PALETTES[theme] };
  };

  const getDrawings = (): DrawingSet | null =>
    meta && {
      schema_version: 2,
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
    daily = null;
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
    emitLayout();
  };

  const applyStyles = () => {
    if (!view) return;
    view.container.style.backgroundColor = PALETTES[theme].background;
    view.chart.setStyles(chartStyles(theme, chartType));
    view.chart.setStyles({
      candle: { priceMark: { last: { line: { color: lastPriceColor }, text: { backgroundColor: lastPriceColor } } } },
    });
  };
  /** 最新價標籤依漲跌上色；除權息日以參考價為基準，和圖例一致。 */
  const lastPriceColor = (): string => {
    const { up, down, flat } = PALETTES[theme];
    const { change: diff } = barChange(bars, bars.length - 1, adjust, meta?.adjust_events ?? []);
    return !diff ? flat : diff > 0 ? up : down;
  };

  const change = (keep: boolean, mutate: () => void) => {
    const previous = bars;
    mutate();
    rebuild();
    reload(keep, previous);
  };

  const infoAt = (index: number): CrosshairInfo | null => {
    const bar = bars[index];
    if (!bar || !view) return null;
    return { bar, ...barChange(bars, index, adjust, meta?.adjust_events ?? []), indicators: view.indicators.valuesAt(index) };
  };
  const crosshairAt = (chart: Chart, x: number | undefined): CrosshairInfo | null => {
    if (x === undefined) return null;
    const [point] = chart.convertFromPixel([{ x }], { paneId: CANDLE }) as { dataIndex?: number }[];
    return point?.dataIndex === undefined ? null : infoAt(point.dataIndex);
  };

  return {
    mount(container) {
      if (view) return;
      registerZhTw();
      const chart = init(container, {
        locale: LOCALE,
        timezone: "UTC",
        styles: chartStyles(theme, chartType),
        layout: { barSpaceLimit: BAR_SPACE },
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
      chart.setStyles(options.builtinLegend === false ? noLegend : builtinLegend);

      const drawings = createDrawingLayer(chart, container, {
        data: drawingData,
        scale: () => priceScale,
        onChange: emitChange,
        onSelect: (id) => listeners.select.forEach((l) => l(id)),
        onTool: (tool) => listeners.tool.forEach((l) => l(tool)),
        onActivate: (id) => listeners.activate.forEach((l) => l(id)),
        onContextMenu: (target) => listeners.menu.forEach((l) => l(target)),
        onError,
      });
      const onLeave = () => listeners.crosshair.forEach((l) => l(null));
      const { background } = container.style;
      // 字型是用到才下載：載入前畫的文字用的是備用字型，到齊後重畫
      const onFonts = () => {
        applyStyles();
        drawings.sync();
      };
      document.fonts.addEventListener("loadingdone", onFonts);
      view = {
        chart,
        container,
        drawings,
        indicators: createIndicatorLayer(chart, () => theme, onError, emitLayout),
        markers: createMarkerLayer(chart, { context: anchorContext, bars: () => bars, theme: () => theme }),
        dispose: () => {
          drawings.dispose();
          container.removeEventListener("mouseleave", onLeave);
          document.fonts.removeEventListener("loadingdone", onFonts);
        },
        background,
      };
      applyStyles();
      if (priceScale !== "linear") this.setPriceScale(priceScale);
      container.addEventListener("mouseleave", onLeave);
      chart.subscribeAction("onCrosshairChange", (data) => {
        if (listeners.crosshair.size === 0) return;
        const info = crosshairAt(chart, (data as Crosshair | undefined)?.x);
        listeners.crosshair.forEach((l) => l(info));
      });
      chart.subscribeAction("onPaneDrag", emitLayout);

      chart.setPeriod({ type: PERIODS[interval], span: 1 });
      if (meta) chart.setSymbol({ ticker: meta.symbol, pricePrecision: 2, volumePrecision: 0 });
      chart.setDataLoader({
        getBars: ({ type, callback }) => callback(type === "init" ? bars.map(toData) : [], false),
      });
      view.indicators.set(indicators);
      drawings.setMagnet(magnet);
      drawings.setContinuous(continuous);
      drawings.setLocked(drawingsLocked);
      drawings.setHidden(drawingsHidden);
      drawings.setItems(parked);
      view.markers.set(markers);
    },

    unmount() {
      if (!view) return;
      parked = [...view.drawings.items()];
      view.drawings.cancel();
      view.dispose();
      view.container.style.background = view.background;
      dispose(view.chart);
      view = null;
    },

    resize() {
      view?.chart.resize();
      emitLayout();
    },

    setTheme(next) {
      theme = next;
      if (!view) return;
      applyStyles();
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
      emitLayout();
    },

    setChartType(next) {
      if (next === chartType) return;
      chartType = next;
      applyStyles();
    },

    setPriceScale(next) {
      priceScale = next;
      if (!view) return;
      const [axis] = view.chart.getYAxes({ paneId: CANDLE });
      if (!axis || axis.name === Y_AXES[next]) return;
      view.chart.overrideYAxis({ paneId: CANDLE, id: axis.id, name: Y_AXES[next] });
      view.indicators.reserveVolume();
    },

    showSince(from) {
      if (!view) return;
      const { chart } = view;
      const first = bars.findIndex((bar) => bar.date >= from);
      const width = chart.getSize(CANDLE, "main")?.width ?? 0;
      if (first < 0 || width <= RIGHT_MARGIN) return;
      const space = (width - RIGHT_MARGIN) / (bars.length - first);
      chart.setBarSpace(Math.min(BAR_SPACE.max, Math.max(BAR_SPACE.min, space)));
      chart.setOffsetRightDistance(RIGHT_MARGIN);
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

    getLatest: () => infoAt(bars.length - 1),
    getPanes: () => view?.indicators.panes() ?? [],
    async snapshot(title) {
      if (!view) return null;
      return withTitle(view.chart.getConvertPictureUrl(true, "png", PALETTES[theme].background), title, PALETTES[theme]);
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

    replaceDrawings(next) {
      if (!meta) return;
      if (view) view.drawings.setItems(next);
      else parked = [...next];
      emitChange();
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

    setMagnet(mode) {
      magnet = mode;
      view?.drawings.setMagnet(mode);
    },
    setContinuousDrawing(on) {
      continuous = on;
      view?.drawings.setContinuous(on);
    },
    setDrawingsLocked(on) {
      drawingsLocked = on;
      view?.drawings.setLocked(on);
    },
    setDrawingsHidden(on) {
      drawingsHidden = on;
      view?.drawings.setHidden(on);
    },
    insertCopy: (item) => view?.drawings.insertCopy(item) ?? null,
    reorderDrawing: (id, move) => view?.drawings.reorder(id, move),
    onDrawingActivate: (listener) => subscribe(listeners.activate, listener),
    onContextMenu: (listener) => subscribe(listeners.menu, listener),
    // 以下由重播工作包（C）實作
    setReplay: () => {},
    getReplay: () => null,
    stepReplay: () => false,
    pickBar: () => () => {},
    onReplayChange: () => () => {},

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
    onLayout: (listener) => subscribe(listeners.layout, listener),
    onError: (listener) => subscribe(listeners.error, listener),
  };
}
