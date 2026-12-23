/**
 * 籌碼與比較標的的資料：依版面設定抓取，交給圖表；並提供開關與增刪的入口。
 * 重播截斷由圖表模組負責（ChartHost.replayDate），這裡交出去的是完整資料。
 */
import { effect, signal, untracked, type ReadonlySignal } from "@preact/signals";

import type { ChartPort, ChipsKind, ChipsPane, CompareSeries } from "../../chart";
import { ApiError, type ApiClient, type BarColumns, type BarsLoader, type Layout, type SymbolMeta } from "../../data";
import { addCompare, patchChips, patchCompare, removeCompare, toggleChips } from "./edits";

export interface ExtrasDeps {
  api: Pick<ApiClient, "getChips">;
  /** 每檔比較標的各用一個載入器：同一個載入器只保留最後一次載入。 */
  createLoader: () => BarsLoader;
  layout: () => Layout | null;
  updateLayout: (edit: (layout: Layout) => Layout) => void;
  port: ReadonlySignal<ChartPort | null>;
  /** 目前顯示的標的；還沒載入時為 null。 */
  symbol: ReadonlySignal<string | null>;
  notify: (message: string) => void;
}

type ChipsData = NonNullable<ChipsPane["data"]>;
/** empty：這一檔沒有收錄。 */
export type ChipsState = "loading" | "ready" | "empty" | "error";
export type CompareState = "loading" | "ready" | "error";

/** 籌碼記住最近幾檔。 */
const CACHE_SYMBOLS = 10;

interface CompareEntry {
  loader: BarsLoader;
  state: CompareState;
  bars: BarColumns | null;
  meta: SymbolMeta | null;
}

export function createExtrasFeed(deps: ExtrasDeps) {
  const { api, createLoader, layout, updateLayout, port, symbol, notify } = deps;
  const chips = signal<Partial<Record<ChipsKind, ChipsState>>>({});
  const compare = signal<Readonly<Record<string, CompareState>>>({});

  // ── 籌碼 ──
  /** 標的 → 各種籌碼；最近用過的排在最後。null＝沒有收錄。 */
  const cache = new Map<string, Partial<Record<ChipsKind, ChipsData | null>>>();
  const running = new Map<ChipsKind, { symbol: string; controller: AbortController }>();
  const failed = new Set<ChipsKind>();
  /** 狀態與錯誤屬於哪一檔。 */
  let current: string | null = null;

  const cached = (kind: ChipsKind) => (current === null ? undefined : cache.get(current)?.[kind]);
  const remember = (code: string, kind: ChipsKind, data: ChipsData | null) => {
    const entry = { ...cache.get(code), [kind]: data };
    cache.delete(code);
    cache.set(code, entry);
    for (const oldest of cache.keys()) {
      if (cache.size <= CACHE_SYMBOLS) break;
      cache.delete(oldest);
    }
  };
  const isEmpty = (data: ChipsData) => Object.entries(data).every(([name, column]) => name === "date" || column.every((v) => v === null));

  const showChips = () => {
    const items = layout()?.chips ?? [];
    chips.value = Object.fromEntries(
      items.map(({ kind }) => {
        const data = cached(kind);
        const state: ChipsState = data ? "ready" : data === null ? "empty" : failed.has(kind) ? "error" : "loading";
        return [kind, state];
      }),
    );
    const panes = items.map((item) => ({ ...item, data: cached(item.kind) ?? null }) as ChipsPane);
    port.value?.setChips(panes);
  };

  const loadChips = async (code: string, kind: ChipsKind): Promise<void> => {
    running.get(kind)?.controller.abort();
    const controller = new AbortController();
    const mine = { symbol: code, controller };
    running.set(kind, mine);
    failed.delete(kind);
    try {
      const { columns } = await api.getChips(code, kind, {}, controller.signal);
      if (running.get(kind) !== mine) return;
      remember(code, kind, isEmpty(columns) ? null : columns);
    } catch (error) {
      // 已換標的或重新抓取：這一次的結果作廢
      if (running.get(kind) !== mine) return;
      if (error instanceof ApiError && error.status === 404) remember(code, kind, null);
      else failed.add(kind);
    }
    running.delete(kind);
    untracked(showChips);
  };

  const syncChips = () => {
    const code = symbol.value;
    const kinds = (layout()?.chips ?? []).map(({ kind }) => kind);
    if (code !== current) {
      failed.clear();
      current = code;
      const entry = code === null ? undefined : cache.get(code);
      if (code !== null && entry) {
        cache.delete(code);
        cache.set(code, entry);
      }
    }
    for (const [kind, { symbol: loading, controller }] of running) {
      if (loading === code && kinds.includes(kind)) continue;
      running.delete(kind);
      controller.abort();
    }
    if (code !== null) for (const kind of kinds) if (cached(kind) === undefined && !running.has(kind) && !failed.has(kind)) void loadChips(code, kind);
  };

  // ── 比較 ──
  const entries = new Map<string, CompareEntry>();

  const showCompare = () => {
    compare.value = Object.fromEntries([...entries].map(([code, { state }]) => [code, state]));
    port.value?.setCompare(
      (layout()?.compare ?? []).flatMap((item): CompareSeries[] => {
        const { bars, meta } = entries.get(item.symbol) ?? {};
        return bars && meta ? [{ ...item, bars, meta }] : [];
      }),
    );
  };

  const loadCompare = async (code: string, entry: CompareEntry): Promise<void> => {
    entry.state = entry.bars ? "ready" : "loading";
    try {
      const outcome = await entry.loader.load(code, (event) => {
        // 只有近期資料時基準日可能還沒到：等整段到齊再畫
        if (event.type === "complete") Object.assign(entry, { bars: event.bars, meta: event.meta, state: "ready" });
      });
      if (outcome === "aborted") return;
    } catch {
      // 重新整理失敗時留著原本的資料
      if (!entry.bars) entry.state = "error";
    }
    if (entries.get(code) === entry) untracked(showCompare);
  };

  const syncCompare = () => {
    const wanted = new Set((layout()?.compare ?? []).map((item) => item.symbol));
    for (const [code, { loader }] of entries) {
      if (wanted.has(code)) continue;
      entries.delete(code);
      loader.cancel();
    }
    for (const code of wanted) {
      if (entries.has(code)) continue;
      const entry: CompareEntry = { loader: createLoader(), state: "loading", bars: null, meta: null };
      entries.set(code, entry);
      void loadCompare(code, entry);
    }
  };

  /** 加入第一檔之前的座標；只存在記憶體，重新整理後還原成線性。 */
  const before = new Map<string, NonNullable<Layout["price_scale"]>>();
  const dropCompare = (code: string) => {
    const doc = layout();
    updateLayout(removeCompare(code, (doc && before.get(doc.id)) ?? "linear"));
  };

  /** 版面變動頻繁（副圖高度、指標參數）：相關的部分沒變就不重畫。 */
  const once = (run: () => void) => {
    let previous: readonly unknown[] = [];
    return (...now: unknown[]) => {
      if (now.length === previous.length && now.every((value, i) => value === previous[i])) return;
      previous = now;
      untracked(run);
    };
  };
  const chipsChanged = once(() => {
    syncChips();
    showChips();
  });
  const compareChanged = once(() => {
    syncCompare();
    showCompare();
  });

  const stop = [
    effect(() => chipsChanged(JSON.stringify(layout()?.chips ?? []), symbol.value, port.value)),
    effect(() => compareChanged(JSON.stringify(layout()?.compare ?? []), port.value)),
    effect(() => {
      const doc = layout();
      const compared = doc?.compare ?? [];
      const main = symbol.value;
      untracked(() => {
        if (main !== null && compared.some((item) => item.symbol === main)) {
          dropCompare(main);
          notify(`${main} 已是主標的，從比較清單移除`);
        } else if (compared.length > 0 && doc?.price_scale !== "percent") {
          // 換成其他座標的線不可比（快捷鍵、別的分頁都可能改到）
          updateLayout((next) => ((next.compare ?? []).length > 0 ? { ...next, price_scale: "percent" } : next));
        }
      });
    }),
  ];

  return {
    /** 各籌碼副圖的載入狀態。 */
    chips,
    /** 各比較標的的載入狀態。 */
    compare,
    /** 開或關一種籌碼副圖。 */
    toggleChips: (kind: ChipsKind) => updateLayout(toggleChips(kind)),
    patchChips: (kind: ChipsKind, patch: Parameters<typeof patchChips>[1]) => updateLayout(patchChips(kind, patch)),
    retryChips(kind: ChipsKind): void {
      if (current === null) return;
      void loadChips(current, kind);
      showChips();
    },
    /** 加入比較；已滿、已在清單中、就是主標的時不動。 */
    addCompare(code: string): void {
      const doc = layout();
      if (!doc || code === symbol.peek()) return;
      if ((doc.compare ?? []).length === 0) before.set(doc.id, doc.price_scale ?? "linear");
      updateLayout(addCompare(code));
    },
    removeCompare: dropCompare,
    patchCompare: (code: string, patch: Parameters<typeof patchCompare>[1]) => updateLayout(patchCompare(code, patch)),
    retryCompare(code: string): void {
      const entry = entries.get(code);
      if (!entry) return;
      void loadCompare(code, entry);
      showCompare();
    },
    setMarks: (on: boolean) => updateLayout((doc) => ({ ...doc, marks: { ...doc.marks, ex_dividend: on } })),
    /** 資料版本變了或伺服器恢復：重抓；完成前與失敗時都留著畫面上原本的。 */
    refresh(): void {
      for (const code of [...cache.keys()]) if (code !== current) cache.delete(code);
      if (current !== null) for (const { kind } of layout()?.chips ?? []) void loadChips(current, kind);
      for (const [code, entry] of entries) void loadCompare(code, entry);
      showChips();
      showCompare();
    },
    dispose(): void {
      stop.forEach((off) => off());
      running.forEach(({ controller }) => controller.abort());
      entries.forEach(({ loader }) => loader.cancel());
    },
  };
}

export type ExtrasFeed = ReturnType<typeof createExtrasFeed>;
