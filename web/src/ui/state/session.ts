/**
 * localStorage 只記「上次開的是哪個版面／標的」這類指標；版面內容在伺服器。
 * 私密模式、停用儲存或內容壞掉時一律當作沒有。
 */
export interface Pointers {
  symbol?: string;
  layoutId?: string;
  watchlistId?: string;
  theme?: "light" | "dark";
}

/** 離開頁面時還沒送出的版面改動，下次載入時補送。 */
export interface PendingLayout {
  id: string;
  changes: Record<string, unknown>;
  at: string;
}

export type StorageSource = () => Pick<Storage, "getItem" | "setItem" | "removeItem">;

const POINTERS = "kstock.session";
const PENDING = "kstock.pending-layout";
const SYMBOL = /^[0-9]{4}[0-9A-Z]{0,2}$/;

export const isSymbol = (value: unknown): value is string => typeof value === "string" && SYMBOL.test(value);

/** 讀寫一筆 JSON；讀不到、壞掉一律是 null，寫不進去就不記（下次用預設值）。 */
export function createJsonStore(source: StorageSource = () => window.localStorage) {
  return {
    read(key: string): Record<string, unknown> | null {
      try {
        const value: unknown = JSON.parse(source().getItem(key) ?? "null");
        return value !== null && typeof value === "object" ? (value as Record<string, unknown>) : null;
      } catch {
        return null;
      }
    },
    write(key: string, value: unknown): void {
      try {
        if (value === null) source().removeItem(key);
        else source().setItem(key, JSON.stringify(value));
      } catch {
        // 私密模式或空間不足
      }
    },
  };
}
export type JsonStore = ReturnType<typeof createJsonStore>;

export function createSession(source?: StorageSource) {
  const { read, write } = createJsonStore(source);

  const load = (): Pointers => {
    const { symbol, layoutId, watchlistId, theme } = read(POINTERS) ?? {};
    return {
      ...(isSymbol(symbol) && { symbol }),
      ...(typeof layoutId === "string" && { layoutId }),
      ...(typeof watchlistId === "string" && { watchlistId }),
      ...((theme === "light" || theme === "dark") && { theme }),
    };
  };

  return {
    load,
    save: (patch: Pointers) => write(POINTERS, { ...load(), ...patch }),
    readPending(): PendingLayout | null {
      const value = read(PENDING);
      return value && typeof value.id === "string" && typeof value.at === "string" && typeof value.changes === "object"
        ? (value as unknown as PendingLayout)
        : null;
    },
    writePending: (pending: PendingLayout | null) => write(PENDING, pending),
  };
}

export type Session = ReturnType<typeof createSession>;
