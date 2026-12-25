/**
 * 線條待送佇列（IndexedDB）。改動先寫進這裡再送出：關分頁、斷網、伺服器重啟後，下次開啟會補送。
 * 每位使用者一個資料庫：甲沒送完的線條，不會在乙登入後送進乙的帳號。
 *
 * 佇列以「分頁 × 代碼」為鍵，分頁之間不互相覆蓋。每個分頁持有一把以自己命名的 Web Lock；
 * 別的分頁排隊等這把鎖，等到了＝那個分頁已關閉，便接手它沒送完的操作。
 * 沒有 Web Locks（非安全內容）時一開啟就接手：伺服器以 op_id 去重，重送無害。
 */
import { createStore, del, get, keys, set } from "idb-keyval";

import { LEGACY_OUTBOX } from "./account/legacy";
import type { DrawingItem } from "./types/user";

export interface QueuedOp {
  op_id: string;
  id: string;
  /** null＝刪除。 */
  item: DrawingItem | null;
  base_rev: number;
  /** 已送出過（可能其實成功、只是回應遺失）：內容不得再改，後續改動另立一筆。 */
  sent: boolean;
}

export interface Outbox {
  /** 覆寫某檔的佇列；空陣列＝清掉。失敗時回報後當作沒有（仍在記憶體內重試）。 */
  put(symbol: string, ops: readonly QueuedOp[]): Promise<void>;
  /** 其他（已關閉的）分頁留下的操作；每檔回呼一次，回呼完成後才從原處刪除。 */
  adopt(receive: (symbol: string, ops: QueuedOp[]) => Promise<void>): void;
}

export interface KeyValue {
  get(key: string): Promise<unknown>;
  set(key: string, value: unknown): Promise<void>;
  delete(key: string): Promise<void>;
  keys(): Promise<string[]>;
}

function idbKeyValue(databaseName: string): KeyValue {
  const store = createStore(databaseName, "ops");
  return {
    get: (key) => get(key, store),
    set: (key, value) => set(key, value, store),
    delete: (key) => del(key, store),
    keys: () => keys<string>(store),
  };
}

type Locks = Pick<LockManager, "request">;
const lockName = (clientId: string) => `kstock-tab-${clientId}`;

export interface OutboxOptions {
  clientId: string;
  userId: string;
  /** 一併接手加入帳號之前、不分人的佇列（只給管理者）。 */
  adoptLegacy?: boolean;
  onError: (error: unknown) => void;
  /** 依資料庫名稱取得儲存空間；測試用。 */
  open?: (databaseName: string) => KeyValue;
  locks?: Locks | undefined;
}

export function createOutbox({ clientId, userId, adoptLegacy = false, onError, open = idbKeyValue, locks = navigator.locks }: OutboxOptions): Outbox {
  const connect = (name: string): KeyValue | null => {
    try {
      return open(name);
    } catch (error) {
      onError(error);
      return null;
    }
  };
  const backend = connect(`${LEGACY_OUTBOX}-${userId}`);
  // 分頁存活期間一直持有；瀏覽器在分頁關閉時釋放
  void locks?.request(lockName(clientId), () => new Promise<never>(() => {})).catch(onError);

  /** 同一鍵的寫入依序執行，舊的佇列不會蓋掉新的。 */
  let chain: Promise<void> = Promise.resolve();
  const guarded = (operation: (kv: KeyValue) => Promise<void>): Promise<void> => {
    const kv = backend;
    if (!kv) return Promise.resolve();
    chain = chain.then(() => operation(kv)).catch(onError);
    return chain;
  };

  const take = async (kv: KeyValue, key: string, receive: (symbol: string, ops: QueuedOp[]) => Promise<void>) => {
    const ops = (await kv.get(key)) as QueuedOp[] | undefined;
    if (!ops) return;
    await receive(key.slice(key.indexOf("/") + 1), ops);
    await kv.delete(key);
  };

  return {
    put: (symbol, ops) =>
      guarded((kv) => {
        const key = `${clientId}/${symbol}`;
        return ops.length > 0 ? kv.set(key, [...ops]) : kv.delete(key);
      }),
    adopt(receive) {
      const run = async (kv: KeyValue) => {
        const others = new Map<string, string[]>();
        for (const key of await kv.keys()) {
          const owner = key.slice(0, key.indexOf("/"));
          if (owner !== clientId) others.set(owner, [...(others.get(owner) ?? []), key]);
        }
        for (const [owner, owned] of others) {
          const takeAll = async () => {
            for (const key of owned) await take(kv, key, receive);
          };
          if (locks) void locks.request(lockName(owner), takeAll).catch(onError);
          else await takeAll();
        }
      };
      for (const kv of [backend, adoptLegacy ? connect(LEGACY_OUTBOX) : null]) if (kv) run(kv).catch(onError);
    },
  };
}
