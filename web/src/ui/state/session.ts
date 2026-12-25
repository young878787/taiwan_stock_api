/** localStorage 只記「這個人上次在這個瀏覽器開的是哪個版面／標的」這類指標；版面內容在伺服器。 */
import { createLocalJson, ownKey, type LocalJson } from "../../data";

export interface Pointers {
  symbol?: string;
  layoutId?: string;
  watchlistId?: string;
}

/** 離開頁面時還沒送出的版面改動，下次載入時補送。 */
export interface PendingLayout {
  id: string;
  changes: Record<string, unknown>;
  at: string;
}

const SYMBOL = /^[0-9]{4}[0-9A-Z]{0,2}$/;

export const isSymbol = (value: unknown): value is string => typeof value === "string" && SYMBOL.test(value);

const record = (value: unknown): Record<string, unknown> => (value !== null && typeof value === "object" ? (value as Record<string, unknown>) : {});

export function createSession(userId: string, store: LocalJson = createLocalJson()) {
  const pointersKey = ownKey("kstock.session", userId);
  const pendingKey = ownKey("kstock.pending-layout", userId);

  const load = (): Pointers => {
    const { symbol, layoutId, watchlistId } = record(store.read(pointersKey));
    return {
      ...(isSymbol(symbol) && { symbol }),
      ...(typeof layoutId === "string" && { layoutId }),
      ...(typeof watchlistId === "string" && { watchlistId }),
    };
  };

  return {
    load,
    save: (patch: Pointers) => store.write(pointersKey, { ...load(), ...patch }),
    readPending(): PendingLayout | null {
      const value = record(store.read(pendingKey));
      return typeof value.id === "string" && typeof value.at === "string" && typeof value.changes === "object"
        ? (value as unknown as PendingLayout)
        : null;
    },
    writePending: (pending: PendingLayout | null) => store.write(pendingKey, pending),
  };
}

export type Session = ReturnType<typeof createSession>;
