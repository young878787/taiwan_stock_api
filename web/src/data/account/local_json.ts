/** localStorage 的 JSON 讀寫。私密模式、停用儲存或內容壞掉時一律當作沒有。 */
export type StorageSource = () => Pick<Storage, "getItem" | "setItem" | "removeItem">;

export interface LocalJson {
  read(key: string): unknown;
  /** null＝刪除。 */
  write(key: string, value: unknown): void;
}

export function createLocalJson(source: StorageSource = () => window.localStorage): LocalJson {
  return {
    read(key) {
      try {
        return JSON.parse(source().getItem(key) ?? "null");
      } catch {
        return null;
      }
    },
    write(key, value) {
      try {
        if (value === null) source().removeItem(key);
        else source().setItem(key, JSON.stringify(value));
      } catch {
        // 私密模式或空間不足：不記，下次用預設值
      }
    },
  };
}

/** 每個人各自一份的鍵：同一個瀏覽器換人登入時互不干擾。 */
export const ownKey = (name: string, userId: string): string => `${name}:${userId}`;
