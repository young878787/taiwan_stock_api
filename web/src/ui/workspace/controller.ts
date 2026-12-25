/**
 * 圖表與資料載入的協調：動態載入圖表模組、分段套用日K、接線條存檔、把版面套到圖表上。
 * 本檔只認得 ChartPort，不碰繪圖函式庫。
 */
import { effect, signal, untracked, type ReadonlySignal } from "@preact/signals";

import type { ChartPort, CrosshairInfo, DrawingConflict, DrawingOptions, DrawingPatch, DrawingStore, DrawingTool, PaneView, SyncStatus, ThemeName } from "../../chart";
import {
  ApiError,
  type ApiClient,
  type BarColumns,
  type BarsLoader,
  type DrawingEvent,
  type DrawingItem,
  type Layout,
  type LiveQuote,
  type Outbox,
  type SymbolMeta,
} from "../../data";
import { isIntraday } from "../../chart/model/intraday";
import type { IndicatorParams } from "../../indicators";
import { quoteOf, type Quote } from "../format/quote";
import { createIntradaySource } from "../live/intraday";
import { clockText, withToday } from "../live/today";
import { createReplayControl } from "../replay/control";

export interface Shown {
  symbol: string;
  meta: SymbolMeta;
  quote: Quote | null;
  /** 原始價日K；盤中另含今天的暫時棒。 */
  columns: BarColumns;
  bars: number;
  /** 伺服器連不上、顯示的是快取。 */
  offline: boolean;
  /** 最後一根是今天的盤中行情：行情的時刻 HH:MM；收盤資料為 null。 */
  liveAt: string | null;
}

export type LoadState =
  | { kind: "loading" }
  | { kind: "ready" }
  /** missing＝沒有這個標的；其餘可以重試。 */
  | { kind: "error"; message: string; reason?: "missing" };

/** 版面讀得太慢時不讓圖表一直等。 */
const LAYOUT_WAIT_MS = 1500;

export interface ControllerDeps {
  api: Pick<ApiClient, "getDrawings" | "postDrawingOps" | "getIntradayBars">;
  outbox: Outbox;
  /** 本分頁的代號：伺服器的改動通知據此略過自己造成的。 */
  clientId: string;
  loader: BarsLoader;
  /** 盤中行情；沒有開啟時是空的。 */
  live: ReadonlySignal<ReadonlyMap<string, LiveQuote>>;
  layout: () => Layout | null;
  theme: () => ThemeName;
  notify: (message: string, alert?: boolean) => void;
}

/** 首屏不含圖表：這裡一被建立就開始下載，和資料同時進行。 */
const loadModule = () => import("../../chart");

export function createChartController({ api, outbox, clientId, loader, live, layout, theme, notify }: ControllerDeps) {
  const requested = signal<string>("");
  const load = signal<LoadState>({ kind: "loading" });
  const shown = signal<Shown | null>(null);
  const tool = signal<DrawingTool | null>(null);
  const selected = signal<string | null>(null);
  const drawings = signal<readonly DrawingItem[]>([]);
  const interval = signal<Layout["interval"]>("1d");
  const port = signal<ChartPort | null>(null);
  /** 十字線所在（或最後一根）的值，與各副圖的位置。 */
  const legend = signal<{ info: CrosshairInfo | null; panes: PaneView[] }>({ info: null, panes: [] });
  const sync = signal<SyncStatus>({ kind: "saved", pending: 0 });
  const history = signal({ undo: 0, redo: 0 });
  /** 同一條線在別處改過：畫面已採伺服器版本，等使用者決定要不要用自己的蓋過去。 */
  const conflicts = signal<readonly DrawingConflict[]>([]);

  const module = loadModule();
  let store: DrawingStore | null = null;
  let openDrawings: ((symbol: string) => Promise<void>) | null = null;
  /** 圖表還沒準備好時先收著的序列。 */
  let waiting: { bars: BarColumns; meta: SymbolMeta } | null = null;
  /** 圖表上目前的標的。 */
  let drawn: string | null = null;
  let indicatorsKey = "";
  /** 庫內的日K；圖表上的另外併入今天的盤中行情。 */
  let loaded: { bars: BarColumns; meta: SymbolMeta; offline: boolean } | null = null;
  /** 圖表上的完整序列（重播時圖表只畫到重播日）。 */
  let source: { symbol: string; bars: BarColumns; meta: SymbolMeta } | null = null;

  const refreshDrawings = () => (drawings.value = [...(port.value?.getDrawings()?.items ?? [])]);
  const refreshHistory = () => {
    if (store && drawn !== null) history.value = replay.history() ?? store.history(drawn);
  };

  const replay = createReplayControl({
    source: () => (drawn !== null && source?.symbol === drawn ? source : null),
    blocked: () => (isIntraday(interval.peek()) ? "分K 不支援重播，請先切換到日、週或月 K" : null),
    notify,
    onChange: () => {
      // 重播期間略過的盤中行情，離開後補上（等重播收尾完）
      if (replay.date.peek() === null) queueMicrotask(tick);
      refreshDrawings();
      refreshHistory();
      const current = shown.peek();
      if (current && source?.symbol === current.symbol) shown.value = { ...current, quote: quoteNow(source.bars, source.meta) };
    },
  });
  let asOf: typeof import("../../chart").asOf | null = null;
  /** 重播中只看得到重播日的行情。 */
  const quoteNow = (bars: BarColumns, meta: SymbolMeta): Quote | null => {
    const date = replay.date.peek();
    const visible = date !== null && asOf ? asOf(bars, meta, date) : { columns: bars, meta };
    return quoteOf(visible.columns, visible.meta);
  };

  const intraday = createIntradaySource({ api, onChange: (columns) => port.peek()?.setIntraday(columns) });
  /** 分K 的來源跟著標的與週期走；圖表上是哪一檔就抓哪一檔。 */
  const syncIntraday = () => intraday.open(drawn !== null && isIntraday(interval.peek()) ? drawn : null);

  /** 庫內日K 併入今天的行情。 */
  const today = ({ bars, meta, offline }: NonNullable<typeof loaded>) => {
    const quote = live.peek().get(meta.symbol);
    const merged = withToday(bars, meta, quote);
    const next = merged ?? { bars, meta };
    return { ...next, offline, liveAt: merged && quote ? clockText(quote.time) : null };
  };
  const present = ({ bars, meta, offline, liveAt }: ReturnType<typeof today>) => {
    shown.value = { symbol: meta.symbol, meta, columns: bars, bars: bars.n, offline, liveAt, quote: quoteNow(bars, meta) };
  };
  let ticked: LiveQuote | undefined;
  /** 盤中行情有變動：只更新最後一根。重播中不動，離開時再補。 */
  function tick(): void {
    const chart = port.peek();
    if (!chart || !loaded || drawn !== loaded.meta.symbol || replay.date.peek() !== null) return;
    const quote = live.peek().get(drawn);
    if (!quote || quote === ticked) return;
    ticked = quote;
    intraday.receive(quote);
    const next = today(loaded);
    if (next.liveAt === null) return;
    source = { symbol: drawn, bars: next.bars, meta: next.meta };
    chart.setSeries(next.bars, next.meta);
    present(next);
  }

  const applyLayout = (next: Layout | null) => {
    const chart = port.value;
    if (!chart || !next) return;
    interval.value = next.interval;
    chart.setInterval(next.interval);
    untracked(syncIntraday);
    chart.setAdjust(next.adjust);
    chart.setChartType(next.chart_type ?? "candle");
    chart.setPriceScale(next.price_scale ?? "linear");
    chart.setInvertScale(next.invert_scale ?? false);
    chart.setMarks({ exDividend: next.marks?.ex_dividend ?? true });
    const key = JSON.stringify(next.indicators);
    if (key !== indicatorsKey) {
      indicatorsKey = key;
      chart.setIndicators(
        next.indicators.map(({ id, params, visible, style, color_index, line, pane }) => ({
          id,
          params: params as IndicatorParams,
          ...(visible !== undefined && { visible }),
          ...(style && { style }),
          ...(color_index !== undefined && { colorIndex: color_index }),
          ...(line && { line }),
          ...(pane && { pane }),
        })),
      );
    }
  };

  const draw = (bars: BarColumns, meta: SymbolMeta) => {
    const chart = port.value;
    if (!chart) {
      waiting = { bars, meta };
      return;
    }
    source = { symbol: meta.symbol, bars, meta };
    chart.setSeries(bars, meta);
    if (drawn !== meta.symbol) {
      drawn = meta.symbol;
      selected.value = null;
      drawings.value = [];
      refreshHistory();
      syncIntraday();
      void openDrawings?.(meta.symbol).then(refreshDrawings);
    }
    // 量測用：連續兩個影格後代表已經畫到畫面上
    requestAnimationFrame(() => requestAnimationFrame(() => performance.mark("kstock:chart", { detail: meta.symbol })));
  };

  const open = async (symbol: string): Promise<void> => {
    const refresh = shown.value?.symbol === symbol && requested.value === symbol && load.value.kind === "ready";
    requested.value = symbol;
    if (symbol !== drawn) replay.abandon();
    if (!refresh) {
      performance.mark("kstock:switch", { detail: symbol });
      load.value = { kind: "loading" };
      port.value?.cancelDrawing();
      port.value?.selectDrawing(null);
    }
    let offline = false;
    const apply = (bars: BarColumns, meta: SymbolMeta) => {
      loaded = { bars, meta, offline };
      ticked = live.peek().get(symbol);
      const next = today(loaded);
      draw(next.bars, next.meta);
      present(next);
      load.value = { kind: "ready" };
    };
    try {
      await loader.load(symbol, (event) => {
        if (event.type === "meta") offline = event.offline;
        // 重新整理同一標的時略過只有近期資料的 tail，免得歷史閃一下不見
        else if (event.type === "complete" || (!refresh && event.bars.n > 0)) apply(event.bars, event.meta);
      });
    } catch (error) {
      if (requested.value !== symbol) return;
      if (refresh) return notify(`${symbol} 更新失敗，顯示的是先前的資料`, true);
      const status = error instanceof ApiError ? error.status : null;
      load.value = {
        kind: "error",
        message: status === 404 ? `沒有 ${symbol} 的資料` : status === 0 ? "連不上伺服器" : `無法載入 ${symbol}`,
        ...(status === 404 && { reason: "missing" as const }),
      };
    }
  };

  return {
    requested,
    load,
    shown,
    tool,
    selected,
    drawings,
    interval,
    port,
    legend,
    sync,
    history,
    conflicts,
    replay,
    /** 分K 的載入狀態。 */
    intraday: { state: intraday.state, refresh: intraday.refresh },
    open,

    /** 掛到容器上；回傳卸載函式。 */
    attach(container: HTMLElement, layoutReady: Promise<unknown>): () => void {
      let disposed = false;
      const cleanups: (() => void)[] = [];
      void Promise.all([module, Promise.race([layoutReady, new Promise((r) => setTimeout(r, LAYOUT_WAIT_MS))])]).then(
        ([chartModule]) => {
          if (disposed) return;
          const chart = chartModule.createChartPort({ theme: theme(), builtinLegend: false });
          const drawingStore = chartModule.createDrawingStore({ api, outbox, clientId });
          chart.mount(container);
          const binding = chartModule.bindDrawingStore(chart, drawingStore);
          store = drawingStore;
          openDrawings = (symbol) => binding.open(symbol);
          asOf = chartModule.asOf;
          port.value = chart;

          cleanups.push(
            chart.onToolChange((next) => (tool.value = next)),
            chart.onSelectionChange((next) => (selected.value = next)),
            chart.onDrawingsChange(refreshDrawings),
            chart.onError((error) => notify(error.message, true)),
            chart.onLayout(() => (legend.value = { info: chart.getLatest(), panes: chart.getPanes() })),
            chart.onCrosshair((info) => (legend.value = { ...legend.value, info: info ?? chart.getLatest() })),
            // 排在 binding 之後訂閱：新內容已套到圖上
            drawingStore.subscribe((event) => {
              if (event.type === "changed") {
                if (event.drawings.symbol === drawn) refreshDrawings();
              } else if (event.type === "status") sync.value = event.status;
              else if (event.type === "history") refreshHistory();
              else if (event.type === "conflict") {
                const others = conflicts.value.filter((c) => c.id !== event.conflict.id);
                conflicts.value = [...others, event.conflict];
              } else if (event.op === "load") notify(`${event.symbol} 的線條讀取失敗，會自動重試`, true);
              else if (event.op === "save") notify(`${event.symbol} 有一條線伺服器不接受，沒有存檔`, true);
              else notify("這條線已在別處改過，無法復原這一步");
            }),
            effect(() => applyLayout(layout())),
            effect(() => {
              if (live.value.size > 0) untracked(tick);
            }),
            replay.attach({ port: chart, store: drawingStore, binding, createScratch: chartModule.createScratch }),
            () => {
              binding.dispose();
              drawingStore.dispose();
              chart.unmount();
            },
          );

          const observer = new ResizeObserver(([entry]) => {
            // 頁面隱藏時大小為 0，不重排
            if (entry && entry.contentRect.width > 0 && entry.contentRect.height > 0) chart.resize();
          });
          observer.observe(container);
          cleanups.push(() => observer.disconnect());

          if (waiting) {
            const { bars, meta } = waiting;
            waiting = null;
            draw(bars, meta);
          }
        },
        () => (load.value = { kind: "error", message: "圖表模組載入失敗，請重新整理" }),
      );
      return () => {
        disposed = true;
        cleanups.splice(0).forEach((off) => off());
        port.value = null;
        drawn = null;
        syncIntraday();
      };
    },

    setTheme: (next: ThemeName) => port.value?.setTheme(next),
    toggleTool(next: DrawingTool, options?: DrawingOptions): void {
      const chart = port.value;
      if (!chart || load.value.kind !== "ready") return;
      if (tool.value === next) chart.cancelDrawing();
      else chart.startDrawing(next, options);
    },
    select: (id: string | null) => port.value?.selectDrawing(id),
    patch: (id: string, patch: DrawingPatch) => port.value?.updateDrawing(id, patch),
    removeSelected(): void {
      if (load.value.kind === "ready" && selected.value !== null) port.value?.removeDrawing(selected.value);
    },
    /**
     * 執行一次線條修改，回傳只復原這一步的方法；沒有產生復原步驟時為 null。
     * 換標的後仍作用在原本那一檔；那一檔之後又改過線條時不動，回傳 false。
     */
    undoable(change: () => void): (() => boolean) | null {
      const symbol = drawn;
      if (symbol === null) return null;
      const replaying = replay.history() !== null;
      const depth = () => (replaying ? replay.history() : store?.history(symbol))?.undo;
      const before = depth();
      change();
      const after = depth();
      if (after === before) return null;
      return () => depth() === after && ((replaying ? replay.undo() : store?.undo(symbol)) ?? false);
    },
    undo: () => replay.undo() ?? (drawn !== null && (store?.undo(drawn) ?? false)),
    redo: () => replay.redo() ?? (drawn !== null && (store?.redo(drawn) ?? false)),
    /** 處理最早的一筆衝突：useMine＝用我的版本蓋過去，否則維持伺服器版本。 */
    resolveConflict(useMine: boolean): void {
      const [conflict, ...rest] = conflicts.value;
      if (!conflict) return;
      conflicts.value = rest;
      if (useMine) store?.overwrite(conflict);
    },
    /** 別的分頁或裝置改了線條。 */
    receive: (event: DrawingEvent) => store?.receive(event),
    /** 斷線期間的通知不補送：重新連上就取一次增量。 */
    refreshDrawings: () => drawn !== null && store?.refresh(drawn),
    /** 取消繪圖或取消選取；有做事回傳 true。 */
    escape(): boolean {
      if (replay.cancelPick()) return true;
      if (tool.value !== null) port.value?.cancelDrawing();
      else if (selected.value !== null) port.value?.selectDrawing(null);
      else return false;
      return true;
    },
    summary: (id: string) => port.value?.getPositionSummary(id) ?? null,
    flush: () => store?.flush(),
  };
}

export type ChartController = ReturnType<typeof createChartController>;
