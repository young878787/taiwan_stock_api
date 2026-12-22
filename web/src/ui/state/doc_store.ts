/**
 * 伺服器文件（版面、自選清單）的本地編輯與自動儲存。
 *
 * 契約沒有版本欄位或條件寫入，所以並行控制在前端做：改動以「操作」保存，送出前先重讀伺服器版本、
 * 把操作套上去再 PUT。別的分頁改過的其他欄位因此保留（合併後發 merged 事件，不靜默覆蓋）；
 * 被別的分頁刪掉的文件不復活（deleted）。重讀與寫入之間的極短空窗仍是 last-write-wins。
 */
import { ApiError } from "../../data";

interface Doc {
  id: string;
  updated_at: string;
}

export interface DocApi<T> {
  get(id: string): Promise<T>;
  put(doc: T): Promise<void>;
}

export type DocEvent<T> =
  | { type: "saved"; id: string }
  /** 送出時併入了伺服器上的其他改動；doc 是合併後的本地視圖。 */
  | { type: "merged"; id: string; doc: T }
  | { type: "deleted"; id: string }
  | { type: "error"; id: string; error: unknown };

export type Operation<T> = (doc: T) => T;

export interface DocStore<T extends Doc> {
  /** 採用伺服器讀到的版本；未送出的改動仍套在它上面。 */
  adopt(doc: T): void;
  /** 新文件：直接 PUT，失敗時保留待送。 */
  create(doc: T): Promise<void>;
  /** 回傳本地視圖；不認得的 id 會丟例外。 */
  update(id: string, operation: Operation<T>): T;
  view(id: string): T | undefined;
  dirty(id: string): boolean;
  /** 尚未送出的欄位值；沒有時為 null。 */
  changes(id: string): Partial<T> | null;
  /** 丟掉文件與待送改動（刪除時）。 */
  forget(id: string): void;
  /** 等進行中的寫入結束（刪除前呼叫，避免刪完又被寫回）。 */
  settle(id: string): Promise<void>;
  flush(): Promise<void>;
  subscribe(listener: (event: DocEvent<T>) => void): () => void;
  dispose(): void;
}

interface Entry<T> {
  base: T;
  isNew: boolean;
  operations: Operation<T>[];
  running: Promise<void> | null;
  timer: ReturnType<typeof setTimeout> | undefined;
}

const stable = (value: unknown): string =>
  JSON.stringify(value, (_key, v: unknown) =>
    v !== null && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.entries(v).sort()) : v,
  );

export function createDocStore<T extends Doc>({
  api,
  debounceMs = 300,
  now = () => new Date().toISOString(),
}: {
  api: DocApi<T>;
  debounceMs?: number;
  now?: () => string;
}): DocStore<T> {
  const entries = new Map<string, Entry<T>>();
  const listeners = new Set<(event: DocEvent<T>) => void>();
  const emit = (event: DocEvent<T>) => listeners.forEach((listener) => listener(event));

  const apply = (doc: T, operations: readonly Operation<T>[]) => operations.reduce((d, op) => op(d), doc);
  const viewOf = (entry: Entry<T>) => apply(entry.base, entry.operations);
  const dirtyEntry = (entry: Entry<T>) => entry.isNew || entry.operations.length > 0;
  const changedElsewhere = (server: T, base: T) =>
    server.updated_at !== base.updated_at && stable({ ...server, updated_at: "" }) !== stable({ ...base, updated_at: "" });

  const drain = async (id: string, entry: Entry<T>): Promise<void> => {
    try {
      while (dirtyEntry(entry) && entries.get(id) === entry) {
        let server: T | null = null;
        if (!entry.isNew) {
          try {
            server = await api.get(id);
          } catch (error) {
            if (!(error instanceof ApiError && error.status === 404)) throw error;
            entries.delete(id);
            emit({ type: "deleted", id });
            return;
          }
          if (entries.get(id) !== entry) return;
        }
        const count = entry.operations.length;
        const merged = server !== null && changedElsewhere(server, entry.base);
        const next = { ...apply(server ?? entry.base, entry.operations), updated_at: now() };
        await api.put(next);
        entry.base = next;
        entry.isNew = false;
        entry.operations.splice(0, count);
        emit({ type: "saved", id });
        if (merged) emit({ type: "merged", id, doc: viewOf(entry) });
      }
    } catch (error) {
      emit({ type: "error", id, error });
    }
  };

  /** 同一文件同時只有一條送出流程。 */
  const persist = (id: string): Promise<void> => {
    const entry = entries.get(id);
    if (!entry) return Promise.resolve();
    clearTimeout(entry.timer);
    entry.running ??= drain(id, entry).finally(() => {
      entry.running = null;
    });
    return entry.running;
  };

  const forget = (id: string) => {
    clearTimeout(entries.get(id)?.timer);
    entries.delete(id);
  };

  return {
    adopt(doc) {
      const entry = entries.get(doc.id);
      if (entry) {
        entry.base = doc;
        entry.isNew = false;
      } else {
        entries.set(doc.id, { base: doc, isNew: false, operations: [], running: null, timer: undefined });
      }
    },
    create(doc) {
      entries.set(doc.id, { base: doc, isNew: true, operations: [], running: null, timer: undefined });
      return persist(doc.id);
    },
    update(id, operation) {
      const entry = entries.get(id);
      if (!entry) throw new Error(`沒有這份文件：${id}`);
      entry.operations.push(operation);
      clearTimeout(entry.timer);
      entry.timer = setTimeout(() => void persist(id), debounceMs);
      return viewOf(entry);
    },
    view(id) {
      const entry = entries.get(id);
      return entry && viewOf(entry);
    },
    dirty(id) {
      const entry = entries.get(id);
      return entry !== undefined && dirtyEntry(entry);
    },
    changes(id) {
      const entry = entries.get(id);
      if (!entry || entry.operations.length === 0) return null;
      const view = viewOf(entry);
      const changed = (Object.keys(view) as (keyof T)[]).filter((key) => stable(view[key]) !== stable(entry.base[key]));
      return changed.length === 0 ? null : (Object.fromEntries(changed.map((key) => [key, view[key]])) as Partial<T>);
    },
    forget,
    settle: (id) => entries.get(id)?.running ?? Promise.resolve(),
    async flush() {
      await Promise.all([...entries].filter(([, entry]) => dirtyEntry(entry)).map(([id]) => persist(id)));
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    dispose() {
      [...entries.keys()].forEach(forget);
      listeners.clear();
    },
  };
}
