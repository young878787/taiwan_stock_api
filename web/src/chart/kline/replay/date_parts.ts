/**
 * 每多一根 K 棒，函式庫就用 Intl 把全部時間戳重新拆成年月日（5,000 根約 13 ms），重播一秒十根會跟不上。
 * 圖表時區固定 UTC，直接由 ISO 字串拆，結果與 Intl 相同。
 */
const FIELDS = [
  ["year", 0, 4],
  ["month", 5, 7],
  ["day", 8, 10],
  ["hour", 11, 13],
  ["minute", 14, 16],
  ["second", 17, 19],
] as const;

export function utcParts(date: Date): Intl.DateTimeFormatPart[] {
  const iso = date.toISOString();
  return FIELDS.map(([type, from, to]) => ({ type, value: iso.slice(from, to) }));
}

/** 只換掉圖表自己的那個格式化物件（由 formatDate 回呼取得）。 */
export function useUtcParts(format: Intl.DateTimeFormat): void {
  if (Object.hasOwn(format, "formatToParts")) return;
  Object.defineProperty(format, "formatToParts", { value: utcParts });
}
