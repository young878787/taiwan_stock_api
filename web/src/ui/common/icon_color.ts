/** 代碼 → 色塊顏色：同一代碼永遠同色。白字對每個底色的對比 ≥ 4.5:1（單元測試把關），不使用任何商標。 */
export const ICON_COLORS = [
  "#b4432f",
  "#9a5b00",
  "#5f6f00",
  "#2c7a3f",
  "#00766c",
  "#0b6fa4",
  "#3f5fc4",
  "#6a4fc0",
  "#9a3fa8",
  "#b53a72",
] as const;

export function iconColor(symbol: string): string {
  // FNV-1a：相鄰代碼也會分散到不同顏色
  let hash = 0x811c9dc5;
  for (const char of symbol) hash = Math.imul(hash ^ char.charCodeAt(0), 0x01000193) >>> 0;
  hash = (hash ^ (hash >>> 15)) >>> 0;
  return ICON_COLORS[hash % ICON_COLORS.length] as string;
}
