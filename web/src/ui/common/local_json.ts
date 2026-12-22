/** localStorage 裡的小設定；私密模式、停用儲存或內容壞掉時一律當作沒有。 */
type Source = () => Pick<Storage, "getItem" | "setItem">;

const local: Source = () => window.localStorage;

export function readLocal(key: string, source: Source = local): unknown {
  try {
    return JSON.parse(source().getItem(key) ?? "null");
  } catch {
    return null;
  }
}

export function writeLocal(key: string, value: unknown, source: Source = local): void {
  try {
    source().setItem(key, JSON.stringify(value));
  } catch {
    // 寫不進去就不記：下次用預設值
  }
}
