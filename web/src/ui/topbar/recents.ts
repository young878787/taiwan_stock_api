/** 最近看過的標的（這台裝置自己的），最新的在前。 */
import { signal } from "@preact/signals";

import { readLocal, writeLocal } from "../common/local_json";
import { isSymbol } from "../state/session";

const KEY = "kstock.recents";
const LIMIT = 9;

export const withRecent = (list: readonly string[], symbol: string): string[] =>
  [symbol, ...list.filter((code) => code !== symbol)].slice(0, LIMIT);

export function createRecents() {
  const saved = readLocal(KEY);
  const list = signal<readonly string[]>(Array.isArray(saved) ? saved.filter(isSymbol).slice(0, LIMIT) : []);
  return {
    list,
    push(symbol: string): void {
      list.value = withRecent(list.value, symbol);
      writeLocal(KEY, list.value);
    },
  };
}
