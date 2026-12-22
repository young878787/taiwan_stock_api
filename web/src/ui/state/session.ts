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

type Source = () => Pick<Storage, "getItem" | "setItem" | "removeItem">;

const POINTERS = "kstock.session";
const PENDING = "kstock.pending-layout";
const SYMBOL = /^[0-9]{4}[0-9A-Z]{0,2}$/;

export const isSymbol = (value: unknown): value is string => typeof value === "string" && SYMBOL.test(value);

export function createSession(source: Source = () => window.localStorage) {
  const read = (key: string): Record<string, unknown> | null => {
    try {
      const value: unknown = JSON.parse(source().getItem(key) ?? "null");
      return value !== null && typeof value === "object" ? (value as Record<string, unknown>) : null;
    } catch {
      return null;
    }
  };
  const write = (key: string, value: unknown): void => {
    try {
      if (value === null) source().removeItem(key);
      else source().setItem(key, JSON.stringify(value));
    } catch {
      // 寫不進去就不記：下次用預設值
    }
  };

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
