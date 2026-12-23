/**
 * 線條逐條同步（設計文件 §6.1「線條逐條同步」）。
 *
 * - 圖表每次改動給整組線條，這裡與上一次比對，換成逐條操作；先寫待送佇列再送出（合併 150 ms）。
 * - 每條操作帶 base_rev＝編輯當時這條線的版本；伺服器上已被改過就是衝突：採伺服器版本並發事件，
 *   使用者可選擇用自己的版本覆蓋。
 * - 同一條線同時最多一筆在途：已送出過的操作內容固定（回應可能遺失），後續改動另立一筆，
 *   等前一筆有結果再以新版本為基礎送出。
 * - 復原／重做：每檔一個堆疊，以反向操作實作，重新整理後不保留。
 */
import type { ApiClient, DrawingEvent, DrawingItem, DrawingOpResult, DrawingSet, Outbox, QueuedOp } from "../../../data";
import { ApiError } from "../../../data";
import type { ChartPort, Unsubscribe } from "../../port";
import { uuid } from "./drawings";

export type DrawingApi = Pick<ApiClient, "getDrawings" | "postDrawingOps">;

export interface DrawingConflict {
  symbol: string;
  id: string;
  /** 我的版本；null＝我刪除了它。 */
  mine: DrawingItem | null;
  /** 伺服器的版本；null＝已在別處刪除。 */
  theirs: DrawingItem | null;
}

export type DrawingStoreEvent =
  /** 線條因伺服器內容、其他分頁或復原而改變：畫面要重畫。 */
  | { type: "changed"; drawings: DrawingSet }
  | { type: "conflict"; conflict: DrawingConflict }
  | { type: "status"; status: SyncStatus }
  | { type: "history" }
  /** load＝讀取失敗；save＝伺服器拒收（不會自動重試）；undo＝那條線已在別處改過。 */
  | { type: "error"; op: "load" | "save" | "undo"; symbol: string; error: unknown };

export interface SyncStatus {
  kind: "saved" | "saving" | "offline";
  /** 還沒存到伺服器的操作數。 */
  pending: number;
}

export interface DrawingStore {
  /** 讀取並回傳目前內容（含未送出的改動）；讀取失敗時發事件並拋出，未送出的改動仍保留。 */
  load(symbol: string): Promise<DrawingSet>;
  save(drawings: DrawingSet): void;
  /** 手上已有的內容（不連網）；從未接觸過這檔時為 null。 */
  current(symbol: string): DrawingSet | null;
  undo(symbol: string): boolean;
  redo(symbol: string): boolean;
  history(symbol: string): { undo: number; redo: number };
  /** 衝突時改用我的版本。 */
  overwrite(conflict: DrawingConflict): void;
  /** 其他分頁或裝置改動的通知。 */
  receive(event: DrawingEvent): void;
  /** 已載入的標的重新取一次增量（重新連線、回到分頁時）。 */
  refresh(symbol: string): void;
  /** 立即送出全部未存的改動；失敗不拋出（保留並自動重試）。 */
  flush(): Promise<void>;
  status(): SyncStatus;
  subscribe(listener: (event: DrawingStoreEvent) => void): Unsubscribe;
  dispose(): void;
}

export interface DrawingStoreOptions {
  api: DrawingApi;
  outbox?: Pick<Outbox, "put" | "adopt">;
  clientId?: string;
  debounceMs?: number;
}

interface Change {
  id: string;
  before: DrawingItem | null;
  after: DrawingItem | null;
}

interface Entry {
  symbol: string;
  items: DrawingItem[];
  loaded: boolean;
  /** 這一版（含）以前的伺服器內容都已反映在 items（有待送操作的線除外）。 */
  rev: number;
  /** 自己寫入後得知、比 rev 新的單條版本。 */
  acked: Map<string, number>;
  queue: QueuedOp[];
  /** 需要取增量。 */
  stale: boolean;
  running: Promise<void> | null;
  timer: ReturnType<typeof setTimeout> | undefined;
  undo: Change[][];
  redo: Change[][];
}

const BATCH_OPS = 100;
/** 單次請求本體上限 1 MiB，留餘裕。 */
const BATCH_BYTES = 400_000;
const HISTORY_LIMIT = 200;
const RETRY_MIN_MS = 2_000;
const RETRY_MAX_MS = 30_000;

/** 內容相同（不計鍵的順序：伺服器回傳的欄位順序與本地建立時不同）。 */
export function sameItem(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const [left, right] = [a as Record<string, unknown>, b as Record<string, unknown>];
  const keys = Object.keys(left).filter((k) => left[k] !== undefined);
  return keys.length === Object.keys(right).filter((k) => right[k] !== undefined).length && keys.every((k) => sameItem(left[k], right[k]));
}

/** 不看 updated_at：判斷「是不是還停在我改完的樣子」。 */
const sameContent = (a: DrawingItem | null, b: DrawingItem | null): boolean =>
  a === null || b === null ? a === b : sameItem({ ...a, updated_at: null }, { ...b, updated_at: null });

const isRejection = (error: unknown): boolean =>
  error instanceof ApiError && error.status >= 400 && error.status < 500 && ![401, 403, 408, 429].includes(error.status);

export function createDrawingStore({ api, outbox, clientId = uuid(), debounceMs = 150 }: DrawingStoreOptions): DrawingStore {
  const entries = new Map<string, Entry>();
  const listeners = new Set<(event: DrawingStoreEvent) => void>();
  const emit = (event: DrawingStoreEvent) => listeners.forEach((listener) => listener(event));
  let offline = false;
  let retryDelay = RETRY_MIN_MS;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  let lastStatus = "";
  let disposed = false;

  const entryOf = (symbol: string): Entry => {
    let entry = entries.get(symbol);
    if (!entry) {
      entry = {
        symbol, items: [], loaded: false, rev: 0, acked: new Map(), queue: [], stale: false,
        running: null, timer: undefined, undo: [], redo: [],
      };
      entries.set(symbol, entry);
    }
    return entry;
  };

  const snapshot = (entry: Entry): DrawingSet => ({
    schema_version: 2,
    symbol: entry.symbol,
    interval: "1d",
    rev: entry.rev,
    items: [...entry.items],
  });

  const status = (): SyncStatus => {
    const pending = [...entries.values()].reduce((sum, entry) => sum + entry.queue.length, 0);
    return { kind: pending === 0 ? "saved" : offline ? "offline" : "saving", pending };
  };
  const emitStatus = () => {
    const next = status();
    const key = `${next.kind}:${next.pending}`;
    if (key === lastStatus) return;
    lastStatus = key;
    emit({ type: "status", status: next });
  };

  const persist = (entry: Entry) => void outbox?.put(entry.symbol, entry.queue);
  const hasPending = (entry: Entry, id: string) => entry.queue.some((op) => op.id === id);
  const itemOf = (entry: Entry, id: string) => entry.items.find((item) => item.id === id) ?? null;

  const place = (entry: Entry, id: string, item: DrawingItem | null): void => {
    const at = entry.items.findIndex((existing) => existing.id === id);
    if (item === null) entry.items = entry.items.filter((existing) => existing.id !== id);
    else if (at >= 0) entry.items = entry.items.with(at, item);
    else {
      // 復原刪除時回到原本的先後（同圖層時後建立的在上）
      const created = Date.parse(item.created_at);
      const next = entry.items.findIndex((existing) => Date.parse(existing.created_at) > created);
      entry.items = entry.items.toSpliced(next < 0 ? entry.items.length : next, 0, item);
    }
  };

  // ── 待送佇列 ──

  const enqueue = (entry: Entry, id: string, item: DrawingItem | null): void => {
    const last = entry.queue.findLast((op) => op.id === id);
    if (last && !last.sent) {
      last.item = item; // 還沒送出：併進同一筆，保留最早的 base_rev
      return;
    }
    const base_rev = last?.base_rev ?? Math.max(entry.rev, entry.acked.get(id) ?? 0);
    entry.queue.push({ op_id: uuid(), id, item, base_rev, sent: false });
  };

  const commit = (entry: Entry, changes: readonly Change[]): void => {
    for (const { id, after } of changes) enqueue(entry, id, after);
    persist(entry);
    emitStatus();
    clearTimeout(entry.timer);
    entry.timer = setTimeout(() => void run(entry), debounceMs);
  };

  // ── 伺服器 → 本地 ──

  const pull = async (entry: Entry): Promise<void> => {
    entry.stale = false; // 讀取途中又收到通知會再設回 true
    let remote: DrawingSet;
    try {
      remote = await api.getDrawings(entry.symbol, entry.loaded ? entry.rev : undefined);
    } catch (error) {
      entry.stale = true;
      throw error;
    }
    const previous = entry.items;
    const keep = (id: string) => hasPending(entry, id);
    if (remote.since_rev === undefined) {
      // 全量：待送的線以本地為準，其餘以伺服器為準
      const local = new Map(previous.filter((item) => keep(item.id)).map((item) => [item.id, item]));
      const known = new Set(remote.items.map((item) => item.id));
      entry.items = [
        ...remote.items.flatMap((item) => (keep(item.id) ? (local.get(item.id) ?? []) : item)),
        ...[...local.values()].filter((item) => !known.has(item.id)),
      ];
    } else {
      for (const item of remote.items) if (!keep(item.id) && !sameItem(itemOf(entry, item.id), item)) place(entry, item.id, item);
      for (const id of remote.deleted ?? []) if (!keep(id)) place(entry, id, null);
    }
    entry.rev = remote.rev ?? 0;
    entry.acked.clear();
    const first = !entry.loaded;
    entry.loaded = true;
    if (first || entry.items !== previous) emit({ type: "changed", drawings: snapshot(entry) });
  };

  // ── 本地 → 伺服器 ──

  /** 每條線取佇列中的第一筆，組成一批。 */
  const nextBatch = (entry: Entry, limit: number): QueuedOp[] => {
    const seen = new Set<string>();
    const batch: QueuedOp[] = [];
    let bytes = 0;
    for (const op of entry.queue) {
      if (seen.has(op.id)) continue;
      seen.add(op.id);
      bytes += 200 + (op.item ? JSON.stringify(op.item).length * 3 : 0); // 中文以 UTF-8 三位元組估
      if (batch.length > 0 && (bytes > BATCH_BYTES || batch.length >= limit)) break;
      batch.push(op);
    }
    return batch;
  };

  const settle = (entry: Entry, op: QueuedOp, result: DrawingOpResult): void => {
    entry.queue = entry.queue.filter((queued) => queued !== op);
    entry.acked.set(op.id, result.rev);
    const later = entry.queue.filter((queued) => queued.id === op.id);
    if (result.status !== "conflict") {
      for (const queued of later) queued.base_rev = result.rev;
      return;
    }
    const mine = later.at(-1) ?? op;
    entry.queue = entry.queue.filter((queued) => queued.id !== op.id);
    const theirs = result.item ?? null;
    place(entry, op.id, theirs);
    emit({ type: "changed", drawings: snapshot(entry) });
    if (sameContent(mine.item, theirs)) return; // 兩邊改成一樣（例如都刪除），不必打擾
    emit({ type: "conflict", conflict: { symbol: entry.symbol, id: op.id, mine: mine.item, theirs } });
  };

  const push = async (entry: Entry, limit = BATCH_OPS): Promise<void> => {
    const batch = nextBatch(entry, limit);
    for (const op of batch) op.sent = true;
    persist(entry);
    try {
      const response = await api.postDrawingOps(entry.symbol, {
        client_id: clientId,
        ops: batch.map(({ op_id, id, item, base_rev }) =>
          item ? { op_id, type: "put", item, base_rev } : { op_id, type: "delete", id, base_rev },
        ),
      });
      const results = new Map(response.results.map((result) => [result.op_id, result]));
      for (const op of batch) {
        const result = results.get(op.op_id);
        if (result) settle(entry, op, result);
      }
      const applied = response.results.filter((result) => result.status === "applied").length;
      // 中間沒有別人的改動就直接前進，否則取一次增量
      if (entry.loaded && response.rev === entry.rev + applied) {
        entry.rev = response.rev;
        entry.acked.clear();
      } else if (entry.loaded && response.rev > entry.rev) entry.stale = true;
      persist(entry);
    } catch (error) {
      if (!isRejection(error)) throw error;
      if (batch.length > 1) return push(entry, 1); // 找出是哪一條不被接受，別的照送
      const [rejected] = batch;
      entry.queue = entry.queue.filter((op) => op.id !== rejected?.id);
      persist(entry);
      // 伺服器不收：畫面回到伺服器的樣子，不留一條看得到卻沒存的線
      if (entry.loaded) {
        entry.rev = 0;
        entry.loaded = false;
        entry.stale = true;
      }
      emit({ type: "error", op: "save", symbol: entry.symbol, error });
    }
  };

  /** 同一標的同時只有一條流程；讀與寫依序，不會用舊的讀取結果蓋掉剛寫入的內容。 */
  const run = (entry: Entry): Promise<void> => {
    clearTimeout(entry.timer);
    // 沒事可做就不起流程：它會同步跑完，finally 先於下面的指派，running 從此清不掉
    if (!entry.running && (disposed || (!entry.stale && entry.queue.length === 0))) return Promise.resolve();
    entry.running ??= (async () => {
      try {
        while (!disposed && (entry.stale || entry.queue.length > 0)) {
          // 先送再讀：關分頁前的最後一次改動不能卡在讀取後面
          await (entry.queue.length > 0 ? push(entry) : pull(entry));
          offline = false;
          retryDelay = RETRY_MIN_MS;
          emitStatus();
        }
      } catch {
        offline = true;
        emitStatus();
        scheduleRetry();
      } finally {
        entry.running = null;
      }
    })();
    return entry.running;
  };

  function scheduleRetry(): void {
    if (disposed) return;
    clearTimeout(retryTimer);
    retryTimer = setTimeout(() => void runAll(), retryDelay);
    retryDelay = Math.min(retryDelay * 2, RETRY_MAX_MS);
  }
  const runAll = async () => {
    clearTimeout(retryTimer);
    await Promise.all([...entries.values()].filter((e) => e.stale || e.queue.length > 0).map(run));
  };

  // ── 復原／重做 ──

  const step = (symbol: string, from: "undo" | "redo", to: "undo" | "redo"): boolean => {
    const entry = entries.get(symbol);
    const changes = entry?.[from].pop();
    if (!entry || !changes) return false;
    const reverse = changes.map(({ id, before, after }) => ({ id, before: after, after: before }));
    emit({ type: "history" });
    if (reverse.some(({ id, before }) => !sameContent(itemOf(entry, id), before))) {
      emit({ type: "error", op: "undo", symbol, error: new Error("線條已在別處改過") });
      return false;
    }
    for (const { id, after } of reverse) place(entry, id, after);
    entry[to].push(reverse);
    commit(entry, reverse);
    emit({ type: "changed", drawings: snapshot(entry) });
    emit({ type: "history" });
    return true;
  };

  outbox?.adopt(async (symbol, ops) => {
    const entry = entryOf(symbol);
    const before = entry.items;
    entry.queue = [...ops, ...entry.queue];
    // 還沒讀過伺服器內容時不必先套用：讀取時會保留待送的線
    for (const { id, item } of ops) place(entry, id, item);
    await outbox.put(symbol, entry.queue);
    if (entry.items !== before && entry.loaded) emit({ type: "changed", drawings: snapshot(entry) });
    emitStatus();
    void run(entry);
  });

  return {
    async load(symbol) {
      const entry = entryOf(symbol);
      while (entry.running) await entry.running;
      entry.running = pull(entry).finally(() => (entry.running = null));
      try {
        await entry.running;
        offline = false;
      } catch (error) {
        offline = true;
        scheduleRetry();
        emit({ type: "error", op: "load", symbol, error });
        throw error;
      }
      if (entry.queue.length > 0) void run(entry);
      emitStatus();
      return snapshot(entry);
    },
    save(drawings) {
      const entry = entryOf(drawings.symbol);
      const next = new Map(drawings.items.map((item) => [item.id, item]));
      const known = new Map(entry.items.map((item) => [item.id, item]));
      const changes: Change[] = [];
      for (const [id, before] of known) if (!next.has(id)) changes.push({ id, before, after: null });
      for (const [id, after] of next) {
        const before = known.get(id) ?? null;
        if (!sameItem(before, after)) changes.push({ id, before, after });
      }
      entry.items = [...drawings.items];
      if (changes.length === 0) return;
      entry.undo = [...entry.undo, changes].slice(-HISTORY_LIMIT);
      entry.redo = [];
      commit(entry, changes);
      emit({ type: "history" });
    },
    current(symbol) {
      const entry = entries.get(symbol);
      return entry ? snapshot(entry) : null;
    },
    undo: (symbol) => step(symbol, "undo", "redo"),
    redo: (symbol) => step(symbol, "redo", "undo"),
    history(symbol) {
      const entry = entries.get(symbol);
      return { undo: entry?.undo.length ?? 0, redo: entry?.redo.length ?? 0 };
    },
    overwrite({ symbol, id, mine }) {
      const entry = entryOf(symbol);
      const change = { id, before: itemOf(entry, id), after: mine };
      place(entry, id, mine);
      commit(entry, [change]);
      emit({ type: "changed", drawings: snapshot(entry) });
    },
    receive({ symbol, rev, client_id }) {
      const entry = entries.get(symbol);
      // 沒載入過的標的不必理會：打開時本來就會讀
      if (!entry?.loaded || client_id === clientId || rev <= entry.rev) return;
      entry.stale = true;
      void run(entry);
    },
    refresh(symbol) {
      const entry = entries.get(symbol);
      if (!entry || (!entry.loaded && !entry.stale)) return;
      entry.stale = true;
      void run(entry);
    },
    flush: runAll,
    status,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    dispose() {
      disposed = true;
      clearTimeout(retryTimer);
      entries.forEach((entry) => clearTimeout(entry.timer));
      listeners.clear();
    },
  };
}

/**
 * 接上圖表與存檔。換標的時呼叫 open（在 port.setSeries 之後）；
 * 舊標的未存的改動會先送出。離開頁面前請呼叫 store.flush()。
 */
export function bindDrawingStore(port: ChartPort, store: DrawingStore) {
  let current: string | null = null;
  /** 重播中：圖上是暫時的線，不存檔；別處的改動照收進 store，但先不畫。 */
  let held = false;
  const show = (drawings: DrawingSet) => {
    if (!held && drawings.symbol === current) port.setDrawings(drawings);
  };
  const unsubscribe = [
    port.onDrawingsChange((drawings) => {
      if (!held) store.save(drawings);
    }),
    store.subscribe((event) => {
      if (event.type === "changed") show(event.drawings);
    }),
  ];
  return {
    async open(symbol: string): Promise<void> {
      current = symbol;
      // 不等舊標的存完：伺服器慢時不能卡住新標的的載入
      const flushed = store.flush();
      const cached = store.current(symbol);
      if (cached) show(cached);
      try {
        show(await store.load(symbol));
      } catch {
        // store 已發出 error 事件
      }
      await flushed;
    },
    /** 圖表與存檔脫鉤，直到 release。 */
    hold() {
      held = true;
    },
    /** 重新接上，並把圖表換回存檔的最新內容。 */
    release() {
      held = false;
      const latest = current === null ? null : store.current(current);
      if (latest) show(latest);
    },
    dispose() {
      unsubscribe.forEach((off) => off());
    },
  };
}

export type DrawingBinding = ReturnType<typeof bindDrawingStore>;
