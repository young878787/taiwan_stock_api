/** 整個終端的狀態與服務；畫面元件只讀這裡的 signal、呼叫這裡的方法。 */
import { computed, effect, signal } from "@preact/signals";

import type { ThemeName } from "../chart";
import { uuid } from "../chart/model/drawing/drawings";
import {
  createApiClient,
  createBarsLoader,
  createIdbCache,
  createOutbox,
  loadSymbolList,
  openEventFeed,
  type Layout,
  type Watchlist,
} from "../data";
import type { DialogState } from "./dialogs";
import { createDrawingUi } from "./drawing/state";
import { createExtrasFeed } from "./extras/feed";
import { ADJUSTS, INTERVALS } from "./format/labels";
import { createCollection } from "./state/collection";
import { DEFAULT_SYMBOL, newLayout } from "./state/defaults";
import { rangeStart, type Range } from "./state/ranges";
import { createJsonStore, createSession, isSymbol } from "./state/session";
import { createStatusPoller, type StatusState } from "./state/status";
import type { SymbolItem } from "./state/symbol_search";
import { createRecents } from "./topbar/recents";
import { arrange, neighbour } from "./watchlist/arrange";
import { createPrefs } from "./watchlist/prefs";
import { createQuotes } from "./watchlist/quotes";
import { createMarketCap } from "./watchlist/use_detail";
import { createChartController } from "./workspace/controller";

export interface Route {
  page: "chart" | "backtest" | "system";
  /** 系統頁要看的執行紀錄。 */
  runId: string;
}

export function parseRoute(hash: string): Route {
  const [path = "", query = ""] = hash.replace(/^#/, "").split("?");
  const page = path === "/system" ? "system" : path === "/backtest" ? "backtest" : "chart";
  return { page, runId: new URLSearchParams(query).get("run") ?? "" };
}

const NOTICE_MS = 8000;

export function createServices() {
  const api = createApiClient();
  const cache = createIdbCache();
  const session = createSession();
  const pointers = session.load();

  const notice = signal("");
  let noticeTimer: ReturnType<typeof setTimeout> | undefined;
  const notify = (message: string) => {
    notice.value = message;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => (notice.value = ""), NOTICE_MS);
  };

  const preferred: ThemeName = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const theme = signal<ThemeName>(pointers.theme ?? preferred);
  const route = signal(parseRoute(location.hash));

  const layouts = createCollection<Layout>({
    label: "版面",
    api: { list: () => api.listLayouts(), get: (id) => api.getLayout(id), put: api.putLayout, delete: api.deleteLayout },
    notify,
    initialId: () => session.load().layoutId,
    onSelect: (layoutId) => session.save({ layoutId }),
    fallback: () => newLayout(),
    pending: session,
  });
  const watchlists = createCollection<Watchlist>({
    label: "自選清單",
    api: { list: () => api.listWatchlists(), get: (id) => api.getWatchlist(id), put: api.putWatchlist, delete: api.deleteWatchlist },
    notify,
    initialId: () => session.load().watchlistId,
    onSelect: (watchlistId) => session.save({ watchlistId }),
  });

  const quotes = createQuotes({ api });
  // 手機的抽屜矮，詳情卡預設收合
  const watchPrefs = createPrefs(!window.matchMedia("(max-width: 760px)").matches);
  const marketCap = createMarketCap(api);
  const recents = createRecents();

  /** 開著的對話框。 */
  const dialog = signal<DialogState | null>(null);
  /** 指標設定的預覽：圖表改用這份清單，但不存進版面；null＝沒有預覽。 */
  const preview = signal<Layout["indicators"] | null>(null);
  const shownLayout = () => {
    const layout = layouts.current.value;
    return layout && preview.value ? { ...layout, indicators: preview.value } : layout;
  };

  const clientId = uuid();
  const chart = createChartController({
    api,
    clientId,
    outbox: createOutbox({ clientId, onError: () => notify("瀏覽器無法保存待送的線條：關閉分頁前請確認狀態列顯示「已儲存」") }),
    loader: createBarsLoader({ api, cache }),
    layout: shownLayout,
    theme: () => theme.peek(),
    notify,
  });
  const drawing = createDrawingUi({
    chart,
    store: createJsonStore(),
    adjust: () => layouts.current.peek()?.adjust ?? "none",
    notify,
    // 非 https 的區網網址沒有 navigator.clipboard
    writeClipboard: async (text) => navigator.clipboard.writeText(text),
  });
  const extras = createExtrasFeed({
    api,
    createLoader: () => createBarsLoader({ api, cache }),
    layout: () => layouts.current.value,
    updateLayout: layouts.update,
    port: chart.port,
    symbol: computed(() => chart.shown.value?.symbol ?? null),
    notify,
  });
  const openSymbol = (symbol: string) => {
    if (!isSymbol(symbol)) return;
    const open = () => {
      session.save({ symbol });
      recents.push(symbol);
      void chart.open(symbol);
    };
    // 換標的就離開重播；重播中畫了線時先問去留
    if (symbol === chart.requested.peek()) open();
    else chart.replay.leave(open);
  };
  /** 切到清單裡畫面上的上一檔／下一檔。 */
  const stepSymbol = (delta: -1 | 1) => {
    const asOf = chart.replay.date.peek();
    const list = watchlists.current.peek();
    const next = list && neighbour(arrange(list, watchPrefs.value.peek().sort, quotes.items.peek(), asOf), chart.requested.peek(), delta);
    if (next && next !== chart.requested.peek()) openSymbol(next);
  };

  const patchLayout = (changes: Partial<Layout>) =>
    layouts.update((doc) =>
      Object.entries(changes).every(([key, value]) => doc[key as keyof Layout] === value) ? doc : { ...doc, ...changes },
    );
  const showRange = ({ interval, span }: Range) => {
    patchLayout({ interval });
    const last = chart.port.peek()?.getLatest()?.bar.date;
    if (last) chart.port.peek()?.showSince(rangeStart(last, span));
  };
  const saveSnapshot = async () => {
    const shown = chart.shown.peek();
    const layout = layouts.current.peek();
    const last = chart.port.peek()?.getLatest()?.bar.date;
    if (!shown || !layout || !last) return;
    const interval = INTERVALS.find(([id]) => id === layout.interval)?.[1] ?? "";
    const adjust = ADJUSTS.find(([id]) => id === layout.adjust)?.[1] ?? "";
    const replaying = chart.replay.date.peek();
    const title = `${shown.symbol} ${shown.meta.name}  ${interval} K・${adjust}  ${replaying ? `重播至 ${replaying}` : `資料至 ${last}`}`;
    const picture = await chart.port.peek()?.snapshot(title);
    if (!picture) return;
    const link = document.createElement("a");
    link.href = picture;
    link.download = `${shown.symbol}_${layout.interval}_${replaying ? `replay_${replaying}` : last}.png`;
    link.click();
  };

  const symbols = signal<readonly SymbolItem[]>([]);
  const symbolsFailed = signal(false);
  const loadSymbols = async () => {
    try {
      const { list } = await loadSymbolList({ api, cache });
      symbols.value = list.symbols;
      symbolsFailed.value = false;
    } catch {
      symbolsFailed.value = true;
    }
  };

  const status = signal<StatusState>({ kind: "loading" });
  let dataVersion: string | null = null;
  const poller = createStatusPoller({
    fetch: (signal) => api.getSystemStatus(signal),
    onChange: (next) => {
      const recovered = status.peek().kind === "offline" && next.kind === "ok";
      status.value = next;
      if (next.kind !== "ok") return;
      // 伺服器恢復：補讀沒讀到的、補送沒存到的
      if (recovered) {
        for (const collection of [layouts, watchlists]) {
          if (collection.state.peek() === "offline") void collection.load();
          else void collection.flush();
        }
        void chart.flush();
        quotes.refresh();
        extras.refresh();
        if (symbolsFailed.peek()) void loadSymbols();
        if (chart.load.peek().kind === "error") openSymbol(chart.requested.peek());
      }
      const version = next.status.data_version;
      quotes.sync(version);
      if (dataVersion !== null && version !== null && version !== dataVersion) {
        void loadSymbols();
        extras.refresh();
        if (chart.load.peek().kind === "ready") void chart.open(chart.requested.peek());
      }
      dataVersion = version ?? dataVersion;
    },
  });

  const layoutReady = layouts.load();

  const start = () => {
    const onHash = () => (route.value = parseRoute(location.hash));
    const onHidden = () => {
      layouts.park();
      watchlists.park();
      void chart.flush();
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") onHidden();
      else {
        void poller.refresh();
        quotes.refresh();
      }
    };
    const onOnline = () => void poller.refresh();
    window.addEventListener("hashchange", onHash);
    window.addEventListener("pagehide", onHidden);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOnline);
    const stopTheme = effect(() => {
      document.documentElement.dataset.theme = theme.value;
      chart.setTheme(theme.value);
    });

    const closeFeed = openEventFeed({ onEvent: chart.receive, onConnect: () => void chart.refreshDrawings() });
    poller.start();
    void watchlists.load();
    void loadSymbols();
    openSymbol(pointers.symbol ?? DEFAULT_SYMBOL);

    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("pagehide", onHidden);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOnline);
      stopTheme();
      closeFeed();
      poller.stop();
    };
  };

  return {
    api,
    notice,
    notify,
    theme,
    toggleTheme() {
      theme.value = theme.value === "dark" ? "light" : "dark";
      session.save({ theme: theme.value });
    },
    route,
    layouts,
    layoutReady,
    patchLayout,
    showRange,
    saveSnapshot,
    watchlists,
    chart,
    drawing,
    extras,
    dialog,
    preview,
    /** 回測頁專用：載入器只保留最後一次載入，和主圖共用會互相取消。 */
    backtestLoader: createBarsLoader({ api, cache }),
    openSymbol,
    stepSymbol,
    quotes,
    watchPrefs,
    marketCap,
    recents,
    symbols,
    symbolsFailed,
    status,
    start,
  };
}

export type Services = ReturnType<typeof createServices>;
