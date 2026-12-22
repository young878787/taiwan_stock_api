/**
 * 圖表與資料載入的協調：動態載入圖表模組、分段套用日K、接線條存檔、把版面套到圖表上。
 * 本檔只認得 ChartPort，不碰繪圖函式庫。
 */
import { effect, signal } from "@preact/signals";

import type { ChartPort, DrawingPatch, DrawingStore, DrawingTool, ThemeName } from "../../chart";
import {
  ApiError,
  type ApiClient,
  type BarColumns,
  type BarsLoader,
  type DrawingItem,
  type Layout,
  type SymbolMeta,
} from "../../data";
import type { IndicatorParams } from "../../indicators";
import { quoteOf, type Quote } from "../format/quote";

export interface Shown {
  symbol: string;
  meta: SymbolMeta;
  quote: Quote | null;
  bars: number;
  /** 伺服器連不上、顯示的是快取。 */
  offline: boolean;
}

export type LoadState = { kind: "loading" } | { kind: "ready" } | { kind: "error"; message: string };

/** 版面讀得太慢時不讓圖表一直等。 */
const LAYOUT_WAIT_MS = 1500;

export interface ControllerDeps {
  api: Pick<ApiClient, "getDrawings" | "putDrawings">;
  loader: BarsLoader;
  layout: () => Layout | null;
  theme: () => ThemeName;
  notify: (message: string) => void;
}

/** 首屏不含圖表：這裡一被建立就開始下載，和資料同時進行。 */
const loadModule = () => import("../../chart");

export function createChartController({ api, loader, layout, theme, notify }: ControllerDeps) {
  const requested = signal<string>("");
  const load = signal<LoadState>({ kind: "loading" });
  const shown = signal<Shown | null>(null);
  const tool = signal<DrawingTool | null>(null);
  const selected = signal<string | null>(null);
  const drawings = signal<readonly DrawingItem[]>([]);
  const interval = signal<Layout["interval"]>("1d");
  const port = signal<ChartPort | null>(null);

  const module = loadModule();
  let store: DrawingStore | null = null;
  let openDrawings: ((symbol: string) => Promise<void>) | null = null;
  /** 圖表還沒準備好時先收著的序列。 */
  let waiting: { bars: BarColumns; meta: SymbolMeta } | null = null;
  /** 圖表上目前的標的。 */
  let drawn: string | null = null;
  let indicatorsKey = "";

  const refreshDrawings = () => (drawings.value = [...(port.value?.getDrawings()?.items ?? [])]);

  const applyLayout = (next: Layout | null) => {
    const chart = port.value;
    if (!chart || !next) return;
    interval.value = next.interval;
    chart.setInterval(next.interval);
    chart.setAdjust(next.adjust);
    const key = JSON.stringify(next.indicators);
    if (key !== indicatorsKey) {
      indicatorsKey = key;
      chart.setIndicators(
        next.indicators.map(({ id, params, visible, style }) => ({
          id,
          params: params as IndicatorParams,
          ...(visible !== undefined && { visible }),
          ...(style && { style }),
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
    chart.setSeries(bars, meta);
    if (drawn !== meta.symbol) {
      drawn = meta.symbol;
      selected.value = null;
      drawings.value = [];
      void openDrawings?.(meta.symbol).then(refreshDrawings);
    }
    // 量測用：連續兩個影格後代表已經畫到畫面上
    requestAnimationFrame(() => requestAnimationFrame(() => performance.mark("kstock:chart", { detail: meta.symbol })));
  };

  const open = async (symbol: string): Promise<void> => {
    const refresh = shown.value?.symbol === symbol && requested.value === symbol && load.value.kind === "ready";
    requested.value = symbol;
    if (!refresh) {
      performance.mark("kstock:switch", { detail: symbol });
      load.value = { kind: "loading" };
      port.value?.cancelDrawing();
      port.value?.selectDrawing(null);
    }
    let offline = false;
    const apply = (bars: BarColumns, meta: SymbolMeta) => {
      draw(bars, meta);
      shown.value = { symbol, meta, bars: bars.n, offline, quote: quoteOf(bars, meta) };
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
      if (refresh) return notify(`${symbol} 更新失敗，顯示的是先前的資料`);
      const status = error instanceof ApiError ? error.status : null;
      load.value = {
        kind: "error",
        message:
          status === 404
            ? `查無 ${symbol} 的資料`
            : status === 0
              ? `無法載入 ${symbol}：無法連線到伺服器`
              : `無法載入 ${symbol}`,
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
    open,

    /** 掛到容器上；回傳卸載函式。 */
    attach(container: HTMLElement, layoutReady: Promise<unknown>): () => void {
      let disposed = false;
      const cleanups: (() => void)[] = [];
      void Promise.all([module, Promise.race([layoutReady, new Promise((r) => setTimeout(r, LAYOUT_WAIT_MS))])]).then(
        ([chartModule]) => {
          if (disposed) return;
          const chart = chartModule.createChartPort({ theme: theme() });
          const drawingStore = chartModule.createDrawingStore({ api });
          chart.mount(container);
          const binding = chartModule.bindDrawingStore(chart, drawingStore);
          store = drawingStore;
          openDrawings = (symbol) => binding.open(symbol);
          port.value = chart;

          let loadFailed = false;
          cleanups.push(
            chart.onToolChange((next) => (tool.value = next)),
            chart.onSelectionChange((next) => (selected.value = next)),
            chart.onDrawingsChange(refreshDrawings),
            chart.onError((error) => notify(error.message)),
            // 排在 binding 之後訂閱：合併結果已套到圖上
            drawingStore.subscribe((event) => {
              if (event.type === "merged") refreshDrawings();
              else if (event.type === "error") {
                if (event.op === "load") loadFailed = true;
                notify(event.op === "load" ? `${event.symbol} 的線條讀取失敗` : `${event.symbol} 的線條儲存失敗，稍後重試`);
              } else if (loadFailed) {
                loadFailed = false;
                refreshDrawings();
              }
            }),
            effect(() => applyLayout(layout())),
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
      };
    },

    setTheme: (next: ThemeName) => port.value?.setTheme(next),
    toggleTool(next: DrawingTool): void {
      const chart = port.value;
      if (!chart || load.value.kind !== "ready") return;
      if (tool.value === next) chart.cancelDrawing();
      else chart.startDrawing(next);
    },
    select: (id: string | null) => port.value?.selectDrawing(id),
    patch: (id: string, patch: DrawingPatch) => port.value?.updateDrawing(id, patch),
    removeSelected(): void {
      if (load.value.kind === "ready" && selected.value !== null) port.value?.removeDrawing(selected.value);
    },
    /** 取消繪圖或取消選取；有做事回傳 true。 */
    escape(): boolean {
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
