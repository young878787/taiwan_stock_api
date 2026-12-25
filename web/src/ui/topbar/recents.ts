/** 最近看過的標的（跟著帳號），最新的在前。 */
import { signal } from "@preact/signals";

import { readPreference, writePreference } from "../account/current";
import { isSymbol } from "../state/session";

const LIMIT = 9;

export const withRecent = (list: readonly string[], symbol: string): string[] =>
  [symbol, ...list.filter((code) => code !== symbol)].slice(0, LIMIT);

export function createRecents() {
  const saved = readPreference("recent_symbols");
  const list = signal<readonly string[]>(Array.isArray(saved) ? saved.filter(isSymbol).slice(0, LIMIT) : []);
  return {
    list,
    push(symbol: string): void {
      list.value = withRecent(list.value, symbol);
      writePreference("recent_symbols", [...list.value]);
    },
  };
}
