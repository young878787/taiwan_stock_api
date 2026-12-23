/** 圖層順序：z 大的在上；相同時後建立的在上，再同則比 id，各裝置看到的順序才一致。 */
import type { DrawingItem } from "../../data";

const zOf = (item: DrawingItem): number => item.z ?? 0;

/** 同 z 時的上下（負＝a 在下）。 */
const byAge = (a: DrawingItem, b: DrawingItem): number => Date.parse(a.created_at) - Date.parse(b.created_at) || (a.id < b.id ? -1 : 1);

/** 由下而上。 */
export const byLayer = (items: readonly DrawingItem[]): DrawingItem[] => [...items].sort((a, b) => zOf(a) - zOf(b) || byAge(a, b));

/** 沿 step 方向掃過去，只有順序不對的才改 z。 */
function assign(order: readonly DrawingItem[], rank: ReadonlyMap<string, number>, step: 1 | -1): Map<string, number> {
  const changed = new Map<string, number>();
  let previous: { z: number; rank: number } | null = null;
  for (const item of step === 1 ? order : [...order].reverse()) {
    const own = rank.get(item.id) as number;
    let z = zOf(item);
    if (previous) {
      // 同 z 時靠建立先後分上下；順序相反就得再差一層
      const limit: number = previous.z + ((own - previous.rank) * step > 0 ? 0 : step);
      if ((limit - z) * step > 0) {
        z = limit;
        changed.set(item.id, z);
      }
    }
    previous = { z, rank: own };
  }
  return changed;
}

/**
 * 把一條線移到由下往上數的第 index 層，回傳新的整組內容。
 * 只改必要的幾條（每條改動都是一筆存檔）；已在該位置時原樣回傳。
 */
export function moveToLayer(items: readonly DrawingItem[], id: string, index: number): readonly DrawingItem[] {
  const order = byLayer(items);
  const from = order.findIndex((item) => item.id === id);
  if (from < 0 || from === index) return items;
  const [moved] = order.splice(from, 1);
  order.splice(index, 0, moved as DrawingItem);
  const rank = new Map([...items].sort(byAge).map((item, i) => [item.id, i]));
  const [up, down] = [assign(order, rank, 1), assign(order, rank, -1)];
  const changed = up.size <= down.size ? up : down;
  const now = new Date().toISOString();
  return items.map((item) => {
    const z = changed.get(item.id);
    return z === undefined ? item : { ...item, z, updated_at: now };
  });
}
