/** 整個終端的狀態與服務；畫面元件只讀這裡的 signal、呼叫這裡的方法。 */
import { computed, effect, signal } from "@preact/signals";

import type { ThemeName } from "../chart";
import { uuid } from "../chart/model/drawing/drawings";
import {
  ApiError,
  createBarsLoader,
  createIdbCache,
  createLocalJson,
  createOutbox,
  createShare,
  isVisible,
  loadSymbolList,
  openEventFeed,
  rememberUser,
  type Layout,
  type Watchlist,
} from "../data";
import { isIntraday } from "../chart/model/intraday";
import { currentAccount } from "./account/current";
import type { DialogState } from "./dialogs";
import { createDrawingUi } from "./drawing/state";
import { createExtrasFeed } from "./extras/feed";
import { createLiveFeed } from "./live/feed";
import { overlayQuotes } from "./live/today";
import { createExporter } from "./shell/exporter";
import { createCollection } from "./state/collection";
import { DEFAULT_SYMBOL, MAX_SYMBOLS, newLayout } from "./state/defaults";
import { rangeStart, type Range } from "./state/ranges";
import { createRemovals } from "./state/removals";
import { createSession, isSymbol } from "./state/session";
import { createStatusPoller, type StatusState } from "./state/status";
import type { SymbolItem } from "./state/symbol_search";
import { createRecents } from "./topbar/recents";
import { arrange, neighbour } from "./watchlist/arrange";
import { addToWatchlist } from "./watchlist/edit";
import { createPrefs } from "./watchlist/prefs";
import { createQuotes } from "./watchlist/quotes";
import { createMarketCap } from "./watchlist/use_detail";
import { createChartController } from "./workspace/controller";
import { createRefresh } from "./workspace/refresh";

export interface Route {
  page: "chart" | "backtest" | "research" | "system";
  /** 系統頁要看的執行紀錄。 */
  runId: string;
  /** 看盤頁網址指定的標的；沒有或不合格式時為空字串。 */
  symbol: string;
}

const PATHS: Record<string, Route["page"]> = { "/system": "system", "/backtest": "backtest", "/research": "research" };
const TITLES: Record<Exclude<Route["page"], "chart">, string> = { backtest: "回測", research: "量化研究", system: "系統" };

export function parseRoute(hash: string): Route {
  const [path = "", query = ""] = hash.replace(/^#/, "").split("?");
  const page = PATHS[path] ?? "chart";
  const params = new URLSearchParams(query);
  const symbol = params.get("symbol")?.toUpperCase();
  return { page, runId: params.get("run") ?? "", symbol: page === "chart" && isSymbol(symbol) ? symbol : "" };
}

export const chartHash = (symbol: string): string => `#/?symbol=${symbol}`;

const NOTICE_MS = 8000;
/** 登出前最多等未送出的改動這麼久；送不完的線條與偏好留在本機，下次登入補送。 */
const SIGN_OUT_WAIT_MS = 3000;

interface Notice {
  text: string;
  alert: boolean;
  /** drawn：通知出現時線條的復原步數。 */
  undo: { run: () => void; drawn: number } | null;
}

export function createServices() {
  const { user, api, preferences } = currentAccount();
  const cache = createIdbCache();
  /** 主圖、比較圖與回測的 K 線：同時要同一檔時共用一次讀取。 */
  const share = createShare();
  const createLoader = () => createBarsLoader({ api, cache, share });
  const session = createSession(user.user_id);
  const pointers = session.load();

  const NO_NOTICE: Notice = { text: "", alert: false, undo: null };
  const notice = signal<Notice>(NO_NOTICE);
  let noticeTimer: ReturnType<typeof setTimeout> | undefined;
  /** alert＝錯誤：讀屏會立刻念出來。undo＝通知旁的「復原」。 */
  const notify = (message: string, alert = false, undo?: () => void): void => {
    notice.value = { text: message, alert, undo: undo ? { run: undo, drawn: chart.history.peek().undo } : null };
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => (notice.value = NO_NOTICE), NOTICE_MS);
  };
  /** 執行通知裡的復原。 */
  const undoNotice = (): void => {
    const { undo } = notice.peek();
    notice.value = NO_NOTICE;
    undo?.run();
  };
  /** Ctrl+Z 與頂欄的復原：先復原通知裡那一步；之後又畫了線時，先復原線條。 */
  const undo = (): void => {
    const pending = notice.peek().undo;
    const steps = chart.history.peek().undo;
    if (pending && (pending.drawn === steps || steps === 0)) undoNotice();
    else chart.undo();
  };

  const preferred: ThemeName = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const savedTheme = preferences.read("theme");
  const theme = signal<ThemeName>(savedTheme === "light" || savedTheme === "dark" ? savedTheme : preferred);
  const route = signal(parseRoute(location.hash));
  const onChart = computed(() => route.value.page === "chart");
  /** 看盤頁顯示過：從別頁開始時，籌碼、比較與側欄的資料等切過來才讀。 */
  const charted = signal(onChart.peek());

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
  /** 盤中行情要跟著的標的；圖表建立後才接上。 */
  const watching = signal("");
  const live = createLiveFeed({
    api,
    clientId,
    symbol: watching,
    watchlist: computed(() => watchlists.current.value?.id ?? null),
    active: onChart,
  });
  const listed = computed(() => overlayQuotes(quotes.items.value, live.quotes.value));
  const chart = createChartController({
    api,
    clientId,
    outbox: createOutbox({
      clientId,
      userId: user.user_id,
      adoptLegacy: user.role === "admin",
      onError: () => notify("瀏覽器無法保存待送的線條：關閉分頁前請確認狀態列顯示「已儲存」", true),
    }),
    loader: createLoader(),
    live: live.quotes,
    layout: shownLayout,
    theme: () => theme.peek(),
    notify,
  });
  const drawing = createDrawingUi({
    chart,
    store: preferences,
    adjust: () => layouts.current.peek()?.adjust ?? "none",
    notify,
    // 非 https 的區網網址沒有 navigator.clipboard
    writeClipboard: async (text) => navigator.clipboard.writeText(text),
  });
  const extras = createExtrasFeed({
    api,
    createLoader,
    layout: () => (charted.value ? layouts.current.value : null),
    updateLayout: layouts.update,
    port: chart.port,
    symbol: computed(() => (charted.value ? (chart.shown.value?.symbol ?? null) : null)),
    notify,
  });
  /** 網址記住標的：重新整理、書籤、多開分頁各看各的。push＝留一筆「上一頁」。 */
  const syncHash = (symbol: string, push: boolean) => {
    const hash = chartHash(symbol);
    if (route.peek().page !== "chart" || location.hash === hash) return;
    history[push ? "pushState" : "replaceState"](null, "", hash);
    route.value = parseRoute(hash);
  };
  const openSymbol = (symbol: string, push = true) => {
    if (!isSymbol(symbol)) return;
    const open = () => {
      session.save({ symbol });
      syncHash(symbol, push && symbol !== chart.requested.peek());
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
    const next = list && neighbour(arrange(list, watchPrefs.value.peek().sort, listed.peek(), asOf), chart.requested.peek(), delta);
    // 逐檔翻看不留「上一頁」，否則要按很多次才退得出去
    if (next && next !== chart.requested.peek()) openSymbol(next, false);
  };

  const patchLayout = (changes: Partial<Layout>) =>
    layouts.update((doc) =>
      Object.entries(changes).every(([key, value]) => doc[key as keyof Layout] === value) ? doc : { ...doc, ...changes },
    );
  const removals = createRemovals({
    layouts,
    watchlists,
    notify,
    removeLines: () => {
      const count = drawing.removable.peek().length;
      const kept = chart.drawings.peek().length - count;
      return { count, kept, undo: chart.undoable(drawing.removeAll) };
    },
  });
  /** 目前清單加入或移出一檔。 */
  const toggleWatched = (symbol: string) => {
    const symbolsIn = watchlists.current.peek()?.symbols ?? [];
    if (symbolsIn.includes(symbol)) removals.symbol(symbol);
    else if (symbolsIn.length >= MAX_SYMBOLS) notify(`一份清單最多 ${MAX_SYMBOLS} 檔`, true);
    else addToWatchlist(watchlists, symbol);
  };
  /** 換週期；分K 不支援重播，要先離開（新畫的線會問去留）。 */
  const showInterval = (interval: Layout["interval"]) => {
    if (isIntraday(interval) && chart.replay.date.peek() !== null) chart.replay.leave(() => patchLayout({ interval }));
    else patchLayout({ interval });
  };
  const showRange = ({ interval, span }: Range) => {
    patchLayout({ interval });
    const last = chart.port.peek()?.getLatest()?.bar.date;
    if (last) chart.port.peek()?.showSince(rangeStart(last, span));
  };

  const symbols = signal<readonly SymbolItem[]>([]);
  const symbolsFailed = signal(false);
  let symbolsTurn = 0;
  const loadSymbols = async () => {
    const turn = ++symbolsTurn;
    try {
      const { list } = await loadSymbolList({ api, cache });
      if (turn !== symbolsTurn) return;
      symbols.value = list.symbols;
      symbolsFailed.value = false;
    } catch {
      if (turn === symbolsTurn) symbolsFailed.value = true;
    }
  };

  /** 待送的寫入：分頁隱藏時也要送。 */
  const flushAll = (): void => {
    for (const { flush } of [layouts, watchlists, chart, preferences]) void flush();
  };
  const refresh = createRefresh({
    active: onChart,
    renew: share.renew,
    quotes,
    extras,
    intraday: chart.intraday,
    chart: { load: chart.load, reopen: () => void chart.open(chart.requested.peek()) },
  });
  const status = signal<StatusState>({ kind: "loading" });
  const poller = createStatusPoller({
    fetch: (signal) => api.getSystemStatus(signal),
    onChange: (next) => {
      const recovered = status.peek().kind === "offline" && next.kind === "ok";
      status.value = next;
      if (next.kind !== "ok") return;
      // 伺服器恢復：補讀沒讀到的、補送沒存到的
      if (recovered) {
        flushAll();
        for (const collection of [layouts, watchlists]) if (collection.state.peek() === "offline") void collection.load();
      }
      const changed = refresh.settled(next.status.data_version, recovered);
      if (changed || (recovered && symbolsFailed.peek())) void loadSymbols();
    },
  });

  const layoutReady = layouts.load();

  const start = () => {
    const onHash = () => {
      route.value = parseRoute(location.hash);
      const { page, symbol } = route.value;
      if (page !== "chart") return;
      if (symbol && symbol !== chart.requested.peek()) openSymbol(symbol, false);
      // 沒指定標的，或重播中的線還沒決定去留：網址跟著畫面
      syncHash(chart.requested.peek(), false);
    };
    const onHidden = () => {
      layouts.park();
      watchlists.park();
      void chart.flush();
      void preferences.flush();
    };
    /** 隱藏期間推送斷過：回前景再補讀線條。 */
    let missed = false;
    const readDrawings = () => {
      missed = !isVisible();
      if (!missed) void chart.refreshDrawings();
    };
    const onVisibility = () => {
      if (!isVisible()) return onHidden();
      // 狀態由輪詢自己補查，回來後一併決定要重讀哪些
      refresh.returned();
      if (missed) readDrawings();
    };
    const onOnline = () => {
      if (isVisible()) poller.check();
      else flushAll();
    };
    const onOffline = () => {
      if (isVisible()) void poller.refresh();
    };
    window.addEventListener("hashchange", onHash);
    window.addEventListener("pagehide", onHidden);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    const stopTheme = effect(() => {
      document.documentElement.dataset.theme = theme.value;
      chart.setTheme(theme.value);
    });

    const stopTitle = effect(() => {
      const symbol = chart.requested.value;
      const name = symbols.value.find((s) => s.symbol === symbol)?.name ?? "";
      const { page } = route.value;
      document.title = `${page === "chart" ? `${symbol} ${name}`.trim() : TITLES[page]} - kstock`;
    });
    const stopWatching = effect(() => {
      watching.value = chart.requested.value;
      live.want(watchlists.current.value?.symbols ?? []);
    });
    const stopCharted = effect(() => {
      if (onChart.value) charted.value = true;
    });
    const stopRefresh = refresh.start();
    const stopLive = live.start();
    const closeFeed = openEventFeed({
      userId: user.user_id,
      onEvent: chart.receive,
      onQuote: live.receive,
      onConnect: () => {
        readDrawings();
        live.connected();
      },
    });
    poller.start();
    void watchlists.load();
    void loadSymbols();
    openSymbol(route.peek().symbol || (pointers.symbol ?? DEFAULT_SYMBOL), false);

    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("pagehide", onHidden);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      stopTheme();
      stopTitle();
      stopWatching();
      stopCharted();
      stopRefresh();
      stopLive();
      closeFeed();
      poller.stop();
    };
  };

  const signOut = async () => {
    const unsent = Promise.all([layouts.flush(), watchlists.flush(), chart.flush(), preferences.flush()]);
    await Promise.race([unsent, new Promise((resolve) => setTimeout(resolve, SIGN_OUT_WAIT_MS))]);
    try {
      await api.logout();
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) return notify("登出失敗：無法連線到伺服器", true);
    }
    rememberUser(createLocalJson(), null); // 其他分頁跟著回到登入畫面
    location.reload();
  };

  return {
    api,
    user,
    signOut,
    notice,
    notify,
    undoNotice,
    undo,
    theme,
    toggleTheme() {
      theme.value = theme.value === "dark" ? "light" : "dark";
      preferences.write("theme", theme.value);
    },
    route,
    charted,
    layouts,
    layoutReady,
    patchLayout,
    showInterval,
    showRange,
    exporter: createExporter({ chart, layout: () => layouts.current.peek(), notify }),
    watchlists,
    chart,
    drawing,
    extras,
    dialog,
    preview,
    /** 回測頁專用：載入器只保留最後一次載入，和主圖共用會互相取消。 */
    backtestLoader: createLoader(),
    openSymbol,
    stepSymbol,
    removals,
    toggleWatched,
    quotes,
    /** 自選清單的行情：收盤資料，盤中以即時行情覆蓋。 */
    listed,
    live,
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
