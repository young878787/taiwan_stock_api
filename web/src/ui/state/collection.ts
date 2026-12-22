/** 版面與自選清單共用：清單、目前選取、增刪改，改動經 doc_store 自動儲存。 */
import { computed, signal } from "@preact/signals";

import { ApiError } from "../../data";
import { createDocStore, type Operation } from "./doc_store";
import type { Session } from "./session";

export interface Named {
  id: string;
  name: string;
  updated_at: string;
}

export interface CollectionApi<T> {
  list(): Promise<T[]>;
  get(id: string): Promise<T>;
  put(doc: T): Promise<void>;
  delete(id: string): Promise<void>;
}

/** offline：清單讀不到；此時的改動只留在記憶體。 */
export type CollectionState = "loading" | "ready" | "offline";

export interface CollectionOptions<T> {
  /** 顯示在通知裡的名稱。 */
  label: string;
  api: CollectionApi<T>;
  notify: (message: string, alert?: boolean) => void;
  /** 上次選的 id。 */
  initialId: () => string | undefined;
  onSelect: (id: string) => void;
  /** 一定要有一份時（版面）：清單是空的就建立它。 */
  fallback?: () => T;
  /** 離開頁面時暫存未送出的改動，下次載入補送。 */
  pending?: Pick<Session, "readPending" | "writePending">;
}

export function createCollection<T extends Named>(options: CollectionOptions<T>) {
  const { label, api, notify, fallback, pending } = options;
  const store = createDocStore<T>({ api });
  const items = signal<T[]>([]);
  const selectedId = signal<string | null>(null);
  const state = signal<CollectionState>("loading");
  const current = computed(() => items.value.find((d) => d.id === selectedId.value) ?? null);
  let failed = false;

  const select = (id: string | null) => {
    selectedId.value = id;
    if (id !== null) options.onSelect(id);
  };
  const replace = (doc: T) => (items.value = items.value.map((d) => (d.id === doc.id ? doc : d)));

  const create = (doc: T): void => {
    items.value = [...items.value, doc];
    select(doc.id);
    if (state.value === "ready") void store.create(doc);
  };

  const drop = (id: string) => {
    items.value = items.value.filter((d) => d.id !== id);
    if (selectedId.value !== id) return;
    const next = items.value[0];
    if (next) select(next.id);
    else if (fallback) create(fallback());
    else selectedId.value = null;
  };

  store.subscribe((event) => {
    if (event.type === "error") {
      if (!failed) notify(`${label}儲存失敗，改動保留在本頁，稍後重試`, true);
      failed = true;
    } else if (event.type === "saved") {
      failed = false;
      if (pending && !store.dirty(event.id) && pending.readPending()?.id === event.id) pending.writePending(null);
    } else if (event.type === "merged") {
      replace(event.doc);
      notify(`${label}「${event.doc.name}」在其他分頁改過，已併入`);
    } else {
      notify(`${label}已在其他分頁刪除，本頁的改動未儲存`, true);
      drop(event.id);
    }
  });

  const restorePending = () => {
    const saved = pending?.readPending();
    if (!pending || !saved) return;
    pending.writePending(null);
    const doc = store.view(saved.id);
    // 之後伺服器上有更新的版本，就不拿舊的暫存去蓋
    if (doc && Date.parse(doc.updated_at) <= Date.parse(saved.at)) {
      replace(store.update(saved.id, (d) => ({ ...d, ...(saved.changes as Partial<T>) })));
    }
  };

  return {
    items,
    selectedId,
    current,
    state,
    async load(): Promise<void> {
      let list: T[];
      try {
        list = await api.list();
      } catch {
        state.value = "offline";
        if (items.value.length === 0 && fallback) {
          const doc = fallback();
          items.value = [doc];
          selectedId.value = doc.id;
        }
        return;
      }
      list.forEach((doc) => store.adopt(doc));
      state.value = "ready";
      items.value = list.map((doc) => store.view(doc.id) ?? doc);
      const wanted = options.initialId();
      const first = items.value.find((d) => d.id === wanted) ?? items.value[0];
      if (first) selectedId.value = first.id;
      else if (fallback) create(fallback());
      else selectedId.value = null;
      restorePending();
    },
    select,
    create,
    /** 改目前這一份；沒有實際變化時不送出。 */
    update(operation: Operation<T>): void {
      const doc = current.value;
      if (!doc) return;
      const next = operation(doc);
      if (next === doc) return;
      replace(state.value === "ready" ? store.update(doc.id, operation) : next);
    },
    async remove(id: string): Promise<void> {
      const doc = items.value.find((d) => d.id === id);
      if (!doc) return;
      if (state.value !== "ready") return drop(id);
      const running = store.settle(id);
      store.forget(id);
      drop(id);
      await running;
      try {
        await api.delete(id);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return;
        notify(`${label}「${doc.name}」刪除失敗`, true);
        store.adopt(doc);
        items.value = [...items.value, doc];
      }
    },
    flush: () => store.flush(),
    /** 離開頁面：先暫存，再嘗試送出。 */
    park(): void {
      const id = selectedId.value;
      const changes = id === null ? null : store.changes(id);
      if (pending && id !== null && changes) {
        pending.writePending({ id, changes: changes as Record<string, unknown>, at: new Date().toISOString() });
      }
      void store.flush();
    },
  };
}

export type Collection<T extends Named> = ReturnType<typeof createCollection<T>>;
