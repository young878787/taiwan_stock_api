/** `ChartPort` 的 klinecharts 實作。函式庫型別不得流出本資料夾。 */
import { dispose, init, registerLocale, type Chart, type Crosshair, type DeepPartial, type KLineData, type Styles } from "klinecharts";

import type { BarColumns, DrawingSet, IntradayColumns } from "../../data";
import { axisText } from "../model/axis_text";
import { barChange } from "../model/change";
import { thousands } from "../model/drawing/position";
import { createDailySeries, type DailySeries } from "../model/replay/daily";
import { createReplay, type Replay } from "../model/replay/replay";
import { isIntraday, lastKeyOf, SESSION_MIN } from "../model/intraday";
import { barTimestamp, buildBars, buildIntradayBars, changedFrom } from "../model/series";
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
  ChipsPane,
  ContextTarget,
  CrosshairInfo,
  DrawingTool,
  DrawingView,
  MagnetMode,
  PriceScale,
  ReplayState,
  SeriesMeta,
  ThemeName,
  Unsubscribe,
} from "../port";
import { createDrawingLayer } from "./drawing_layer";
import { createExtras } from "./extras/extras";
import { firstVisible, PERCENT_AXIS } from "./extras/percent_axis";
import { CANDLE, type ChartHost } from "./host";
import { createIndicatorLayer } from "./indicator_layer";
import { createMarkerLayer } from "./marker_layer";
import { useUtcParts } from "./replay/date_parts";
import { listenPick } from "./replay/pick";
import { chartPicture, withTitle } from "./snapshot";
import { chartStyles, PALETTES } from "./theme";
import { createViewport } from "./viewport/viewport";

const PERIODS = {
  "15m": { type: "minute", span: 15 },
  "1h": { type: "hour", span: 1 },
  "4h": { type: "hour", span: 4 },
  "1d": { type: "day", span: 1 },
  "1w": { type: "week", span: 1 },
  "1mo": { type: "month", span: 1 },
} as const;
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

const toData = (bar: ChartBar, timestamp = barTimestamp(bar.date)): Data => ({
  timestamp,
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

const Y_AXES = { linear: "normal", log: "logarithm", percent: PERCENT_AXIS } as const;
/** 最後一根右側留白的像素。 */
const RIGHT_MARGIN = 56;
const BAR_SPACE = { min: 1, max: 100 };
/** 進入重播時重播日那根的位置（佔圖寬的比例）：留右側空白給接下來的 K 棒。 */
const REPLAY_ANCHOR = 0.75;

interface Listeners {
  change: Set<(drawings: DrawingSet) => void>;
  select: Set<(id: string | null) => void>;
  tool: Set<(tool: DrawingTool | null) => void>;
  crosshair: Set<(info: CrosshairInfo | null) => void>;
  layout: Set<() => void>;
  activate: Set<(id: string) => void>;
  menu: Set<(target: ContextTarget) => void>;
  replay: Set<(state: ReplayState | null) => void>;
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
  let intraday: IntradayColumns | null = null;
  let bars: readonly ChartBar[] = [];
  let timeline: Timeline = createTimeline([], interval);
  let indicators: readonly ChartIndicator[] = [];
  let chips: readonly ChipsPane[] = [];
  let updatedAt: string | undefined;
  /** 尚未掛載時先收著的線條。 */
  let parked: DrawingSet["items"] = [];
  let markers: readonly ChartMarker[] = [];
  /** 日 K 原始價（部位走勢、漲跌停價、手繪位置用）；用到才算。 */
  let daily: DailySeries | null = null;
  /** 繪圖的共通開關：重新掛載後照舊。 */
  let magnet: MagnetMode = "off";
  let continuous = false;
  let drawingsLocked = false;
  let drawingsHidden = false;
  /** 重播中：bars、timeline、除權息事件一律取自這裡，不得再碰完整序列。 */
  let replay: Replay | null = null;
  /** 進入重播前的視窗，離開時還原。 */
  let returnTo: { interval: ChartInterval; barSpace: number; date: string; x: number } | null = null;
  /** 函式庫提供的追加／更新一根的入口（DataLoader.subscribeBar）。 */
  let pushBar: ((data: KLineData) => void) | null = null;
  let stopPicking: Unsubscribe | null = null;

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
    replay: new Set(),
    error: new Set(),
  };
  const emitLayout = () => listeners.layout.forEach((l) => l());
  /** 十字線在圖上的位置；不在圖上時為 undefined。 */
  let crosshairX: number | undefined;
  const emitValues = () => {
    emitLayout();
    const info = view && crosshairAt(view.chart, crosshairX);
    if (info) listeners.crosshair.forEach((l) => l(info));
  };
  const onError = (error: ChartError) => listeners.error.forEach((l) => l(error));

  const events = () => replay?.events ?? meta?.adjust_events ?? [];

  const items = () => view?.drawings.items() ?? parked;
  const anchorContext = () =>
    meta && bars.length > 0
      ? { timeline, interval, adjust, events: events(), tickRule: meta.tick_rule }
      : null;
  const drawingData = () => {
    const anchor = anchorContext();
    if (!anchor) return null;
    daily ??= createDailySeries(columns as BarColumns, meta as SeriesMeta);
    const { days, timeline: dailyTimeline } = daily.at(replay?.state.date ?? null);
    const bucketDate = replay ? replay.axisDateAt : undefined;
    return { anchor: { ...anchor, daily: dailyTimeline, ...(bucketDate && { bucketDate }) }, bars, days, daily: dailyTimeline, palette: PALETTES[theme] };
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
    const replayDate = replay?.state.date;
    replay = null;
    try {
      if (replayDate !== undefined && columns && meta && !isIntraday(interval)) replay = createReplay({ columns, meta, adjust, interval }, replayDate);
      if (replay) return void ({ bars, timeline } = replay);
      if (!columns || !meta) bars = [];
      else if (isIntraday(interval)) bars = intraday ? buildIntradayBars(intraday, meta.adjust_events, adjust, interval) : [];
      else bars = buildBars(columns, meta, adjust, interval);
    } catch (error) {
      bars = [];
      onError({ code: "series", message: error instanceof Error ? error.message : String(error), cause: error });
    }
    timeline = createTimeline(
      bars.map((b) => b.date),
      interval,
    );
  };

  const host: ChartHost = {
    view: () => view,
    bars: () => bars,
    timeline: () => timeline,
    interval: () => interval,
    adjust: () => adjust,
    scale: () => priceScale,
    theme: () => theme,
    meta: () => meta,
    columns: () => columns,
    replayDate: () => replay?.state.date ?? null,
    events,
    panes: () => [...(view?.indicators.paneEntries() ?? []), ...extras.panes()],
    emitLayout,
    emitCrosshair: (index) => {
      const info = index === null ? null : infoAt(index);
      listeners.crosshair.forEach((l) => l(info));
    },
    emitValues,
    onError,
  };
  const viewport = createViewport(host);
  const extras = createExtras(host);
  const syncPanes = () =>
    viewport.syncPanes([
      ...indicators.flatMap(({ pane }, index) => (pane ? [{ key: { kind: "indicator" as const, index }, size: pane }] : [])),
      ...chips.flatMap(({ kind, pane }) => (pane ? [{ key: { kind: "chips" as const, chips: kind }, size: pane }] : [])),
    ]);

  const xOf = (chart: Chart, dataIndex: number): number | null => {
    const point = chart.convertToPixel({ dataIndex }, { paneId: CANDLE }) as { x?: number };
    return point.x ?? null;
  };

  /** 重新餵資料給圖表。keep 時讓可見範圍右端那根留在原本的像素位置。 */
  const reload = (keep: boolean, previous: readonly ChartBar[]) => {
    if (!view) return;
    const { chart, drawings } = view;
    const last = Math.min(chart.getVisibleRange().to, previous.length) - 1;
    const reference = keep ? previous[last] : undefined;
    const before = reference ? xOf(chart, last) : null;

    const symbolChanged = meta !== null && chart.getSymbol()?.ticker !== meta.symbol;
    const [period, current] = [PERIODS[interval], chart.getPeriod()];
    const periodChanged = current?.type !== period.type || current.span !== period.span;
    if (periodChanged) chart.setPeriod(period);
    if (meta && symbolChanged) chart.setSymbol({ ticker: meta.symbol, pricePrecision: 2, volumePrecision: 0 });
    if (!periodChanged && !symbolChanged) chart.resetData();

    if (reference && before !== null) {
      const minutes = current?.type === "minute" ? current.span : current?.type === "hour" ? current.span * 60 : SESSION_MIN;
      // 分K 只有近期：原本看的日期更早時停在最舊的一根
      const after = xOf(chart, Math.max(0, timeline.indexOf(periodChanged ? lastKeyOf(reference.date, minutes, interval) : reference.date)));
      if (after !== null) chart.scrollByDistance(before - after);
    }
    drawings.sync();
    view.markers.sync();
    extras.sync();
    viewport.axisRebuilt();
    emitLayout();
  };

  const applyStyles = () => {
    if (!view) return;
    view.container.style.backgroundColor = PALETTES[theme].background;
    view.chart.setStyles(chartStyles(theme, chartType));
    view.chart.setStyles({
      candle: { priceMark: { last: { line: { color: lastPriceColor }, text: { backgroundColor: lastPriceColor } } } },
      crosshair: stopPicking
        ? { horizontal: { show: false }, vertical: { line: { color: PALETTES[theme].drawing, size: 2, style: "solid" } } }
        : { horizontal: { show: true }, vertical: { line: { size: 1, style: "dashed" } } },
    });
  };
  /** 最新價標籤依漲跌上色；除權息日以參考價為基準，和圖例一致。 */
  const lastPriceColor = (): string => {
    const { up, down, flat } = PALETTES[theme];
    const { change: diff } = barChange(bars, bars.length - 1, adjust, events());
    return !diff ? flat : diff > 0 ? up : down;
  };

  const dataOf = (bar: ChartBar, index: number): Data => toData(bar, replay?.timestampAt(index));

  /** 把最後一根移到指定的 x。 */
  const placeLast = (x: number) => {
    if (!view) return;
    const at = xOf(view.chart, bars.length - 1);
    if (at !== null) view.chart.scrollByDistance(x - at);
  };
  const chartWidth = () => view?.chart.getSize(CANDLE, "main")?.width ?? 0;

  /** 往後走而歷史沒變：只把新的 K 棒交給函式庫，不整批重載。 */
  const append = (from: number) => {
    if (!view || !pushBar) return;
    for (let i = from; i < bars.length; i++) pushBar(dataOf(bars[i] as ChartBar, i));
    view.drawings.advance();
    extras.advance();
    if (markers.length > 0) view.markers.sync();
    // 指標在微任務中重算、算完會自己通知；這時就通知會讓圖例的指標值閃一下空白
    if (view.chart.getIndicators().length === 0) emitLayout();
  };

  let announced: ReplayState | null = null;
  const emitReplay = () => {
    const state = replay?.state ?? null;
    if (state?.date === announced?.date && state?.atEnd === announced?.atEnd) return;
    announced = state;
    listeners.replay.forEach((l) => l(state));
  };

  const change = (keep: boolean, mutate: () => void) => {
    const previous = bars;
    mutate();
    rebuild();
    reload(keep, previous);
    emitReplay();
  };

  /** 同一標的的資料更新：只有最後一根變動（盤中）就只更新那根，看哪裡、正在畫的線都不受影響。 */
  const refresh = (mutate: () => void) => {
    const previous = bars;
    const known = events().length;
    mutate();
    rebuild();
    const from = replay || events().length !== known ? null : changedFrom(previous, bars);
    if (from === null || !pushBar) reload(true, previous);
    else append(from);
    emitReplay();
  };

  const infoAt = (index: number): CrosshairInfo | null => {
    const bar = bars[index];
    if (!bar || !view) return null;
    return { bar, ...barChange(bars, index, adjust, events()), indicators: view.indicators.valuesAt(index), ...extras.valuesAt(index) };
  };
  const crosshairAt = (chart: Chart, x: number | undefined): CrosshairInfo | null => {
    if (x === undefined) return null;
    const [point] = chart.convertFromPixel([{ x }], { paneId: CANDLE }) as { dataIndex?: number }[];
    return point?.dataIndex === undefined ? null : infoAt(point.dataIndex);
  };

  return {
    ...viewport.port,
    ...extras.port,
    setChips(next) {
      chips = next;
      extras.port.setChips(next);
      if (view) syncPanes();
      emitLayout();
    },
    getRows(scope) {
      const chart = view?.chart;
      // 函式庫的可視範圍含左緣外的一根：匯出的第一列要是畫面上看得到的
      const [from, to] = scope === "visible" && chart ? [firstVisible(chart), Math.min(bars.length, chart.getVisibleRange().to)] : [0, bars.length];
      return Array.from({ length: Math.max(0, to - from) }, (_, i) => infoAt(from + i)).filter((row) => row !== null);
    },

    mount(container) {
      if (view) return;
      registerZhTw();
      const chart = init(container, {
        locale: LOCALE,
        timezone: "UTC",
        styles: chartStyles(theme, chartType),
        layout: { barSpaceLimit: BAR_SPACE },
        formatter: {
          formatDate: ({ dateTimeFormat, timestamp, template }) => {
            useUtcParts(dateTimeFormat);
            return axisText(timeline.dateOfTimestamp(timestamp), template);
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
      const onLeave = () => {
        crosshairX = undefined;
        listeners.crosshair.forEach((l) => l(null));
      };
      // 觸控收起十字線時函式庫不發事件：整個觸控過程十字線都沒動過，就是收起了
      let touched = false;
      const onTouchStart = () => (touched = false);
      const onTouchEnd = () => !touched && onLeave();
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
          container.removeEventListener("touchstart", onTouchStart, true);
          container.removeEventListener("touchend", onTouchEnd);
          document.fonts.removeEventListener("loadingdone", onFonts);
        },
        background,
      };
      applyStyles();
      if (priceScale !== "linear") this.setPriceScale(priceScale);
      container.addEventListener("mouseleave", onLeave);
      container.addEventListener("touchstart", onTouchStart, { capture: true, passive: true });
      container.addEventListener("touchend", onTouchEnd);
      chart.subscribeAction("onCrosshairChange", (data) => {
        touched = true;
        if (listeners.crosshair.size === 0) return;
        crosshairX = (data as Crosshair | undefined)?.x;
        const info = crosshairAt(chart, crosshairX);
        listeners.crosshair.forEach((l) => l(info));
      });
      chart.subscribeAction("onPaneDrag", emitLayout);

      chart.setPeriod(PERIODS[interval]);
      if (meta) chart.setSymbol({ ticker: meta.symbol, pricePrecision: 2, volumePrecision: 0 });
      chart.setDataLoader({
        getBars: ({ type, callback }) => callback(type === "init" ? bars.map(dataOf) : [], false),
        subscribeBar: ({ callback }) => void (pushBar = callback),
        unsubscribeBar: () => void (pushBar = null),
      });
      view.indicators.set(indicators);
      drawings.setMagnet(magnet);
      drawings.setContinuous(continuous);
      drawings.setLocked(drawingsLocked);
      drawings.setHidden(drawingsHidden);
      drawings.setItems(parked);
      view.markers.set(markers);
      const detach = [viewport.attach(), extras.attach()];
      const { dispose: disposeView } = view;
      view.dispose = () => {
        detach.forEach((off) => off());
        disposeView();
      };
      syncPanes();
    },

    unmount() {
      if (!view) return;
      stopPicking?.();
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
      extras.sync();
      emitValues(); // 圖例的顏色也跟著主題
    },

    setSeries(nextColumns, nextMeta) {
      const sameSymbol = meta?.symbol === nextMeta.symbol;
      if (!sameSymbol) {
        stopPicking?.();
        replay = null;
        intraday = null;
        returnTo = null;
        updatedAt = undefined;
        parked = [];
        markers = [];
        view?.markers.set(markers);
        view?.drawings.cancel();
        view?.drawings.setItems([]);
      }
      const apply = () => {
        columns = nextColumns;
        meta = nextMeta;
      };
      if (sameSymbol) refresh(apply);
      else change(false, apply);
    },

    setIntraday(next) {
      if (next === intraday) return;
      if (isIntraday(interval)) refresh(() => (intraday = next));
      else intraday = next;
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
      extras.indicatorsChanged();
      if (view) syncPanes();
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
      viewport.axisRebuilt();
      extras.sync();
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
    getPanes: () =>
      host.panes().flatMap(({ key, paneId }) => {
        const bounds = view?.chart.getSize(paneId);
        return bounds ? [{ key, top: bounds.top, height: bounds.height }] : [];
      }),
    async snapshot(title) {
      if (!view) return null;
      const paneIds = host.panes().map(({ paneId }) => paneId);
      return withTitle(chartPicture(view.chart, view.container, paneIds, PALETTES[theme]), title, PALETTES[theme]);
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
              ...(anchor.clock !== undefined && { clock: anchor.clock }),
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
    setReplay(date) {
      if (!columns || !meta || isIntraday(interval) || (date === null && !replay)) return;
      const next = date === null ? null : createReplay({ columns, meta, adjust, interval }, date);
      if (date !== null && !next) return;
      view?.drawings.cancel();
      const entering = !replay;
      const { chart } = view ?? {};
      if (chart && entering) {
        const last = Math.min(chart.getVisibleRange().to, bars.length) - 1;
        const x = xOf(chart, last);
        const reference = bars[last];
        returnTo = reference && x !== null ? { interval, barSpace: chart.getBarSpace().bar, date: reference.date, x } : null;
      }
      // 點選的那根留在原位；太靠左或在畫面外時移到右側，後面的 K 棒才看得到
      const width = chartWidth();
      const target = next ? timeline.indexOf(next.state.date) : 0;
      const at = chart && xOf(chart, target);
      const x = at && at >= width / 2 && at <= width - RIGHT_MARGIN ? at : width * REPLAY_ANCHOR;

      change(false, () => (replay = next));
      if (next) return placeLast(x);
      const back = returnTo;
      returnTo = null;
      if (!chart || back?.interval !== interval) return;
      chart.setBarSpace(back.barSpace);
      const now = xOf(chart, timeline.indexOf(back.date));
      if (now !== null) chart.scrollByDistance(back.x - now);
    },
    getReplay: () => replay?.state ?? null,
    stepReplay(count) {
      const previous = bars;
      const move = replay?.step(count);
      if (!replay || !move) return false;
      ({ bars, timeline } = replay);
      if (move.kind === "append") append(move.from);
      else if (view) {
        // 最後一根在畫面上時釘在原位（和追加時相同），否則不動使用者正在看的地方
        const x = xOf(view.chart, previous.length - 1);
        const pinned = x !== null && x <= chartWidth();
        reload(!pinned, previous);
        if (pinned) placeLast(x);
      }
      emitReplay();
      return true;
    },
    pickBar(listener) {
      stopPicking?.();
      if (!view) return () => {};
      const { chart, container } = view;
      const off = listenPick(container, (x) => {
        const [point] = chart.convertFromPixel([{ x }], { paneId: CANDLE }) as { dataIndex?: number }[];
        const bar = bars[Math.min(bars.length - 1, Math.max(0, point?.dataIndex ?? 0))];
        if (bar) listener(bar.date);
      });
      const stop = () => {
        if (stopPicking !== stop) return;
        stopPicking = null;
        off();
        applyStyles();
      };
      stopPicking = stop;
      applyStyles();
      return stop;
    },
    onReplayChange: (listener) => subscribe(listeners.replay, listener),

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
