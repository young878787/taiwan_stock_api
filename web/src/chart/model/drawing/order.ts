/** 圖層順序：z 大的在上；相同時後建立的在上，再同則比 id，各裝置看到的順序才一致。 */
import type { DrawingItem } from "../../../data";
import type { LayerMove } from "../../port";

const LIMIT = 1_000_000;

const compare = (a: DrawingItem, b: DrawingItem): number =>
  (a.z ?? 0) - (b.z ?? 0) || Date.parse(a.created_at) - Date.parse(b.created_at) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);

/** 由下到上。 */
export const sortByLayer = (items: readonly DrawingItem[]): DrawingItem[] => [...items].sort(compare);

/** 移動一條線後需要改的 z（id → 新值）；已在該位置時為空。盡量只改被移動的那一條。 */
export function reorder(items: readonly DrawingItem[], id: string, move: LayerMove): Map<string, number> {
  const changes = new Map<string, number>();
  const sorted = sortByLayer(items);
  const from = sorted.findIndex((item) => item.id === id);
  const last = sorted.length - 1;
  const to = { front: last, back: 0, forward: Math.min(last, from + 1), backward: Math.max(0, from - 1) }[move];
  const moved = sorted[from];
  if (!moved || to === from) return changes;
  sorted.splice(from, 1);
  sorted.splice(to, 0, moved);

  const [below, above] = [sorted[to - 1], sorted[to + 1]];
  const fits = (z: number): boolean => {
    const candidate = { ...moved, z };
    return Math.abs(z) <= LIMIT && (!below || compare(below, candidate) < 0) && (!above || compare(candidate, above) < 0);
  };
  const near = to > from ? (below?.z ?? 0) : (above?.z ?? 0);
  const z = [near, near + (to > from ? 1 : -1)].find(fits);
  if (z !== undefined) return changes.set(id, z);
  // 中間沒有空位：整組重新編號
  sorted.forEach((item, i) => {
    if ((item.z ?? 0) !== i) changes.set(item.id, i);
  });
  return changes;
}
