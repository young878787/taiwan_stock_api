/** 參數熱圖的資料（無 DOM）：每格的目標值與相鄰格的中位數。 */
import type { OptimizeResult } from "../../data";
import type { Scalar } from "./space";

type Axis = OptimizeResult["axes"][number];
type Trial = OptimizeResult["trials"][number];

export interface Cell {
  /** 這一格的目標值；有第三個以上的參數時是那些組合的中位數。 */
  value: number | null;
  trials: number;
  /** 上下左右與對角（最多 8 格）的中位數。 */
  around: number | null;
}

export function median(values: readonly number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? (sorted[middle] as number) : ((sorted[middle - 1] as number) + (sorted[middle] as number)) / 2;
}

const key = (x: Scalar, y: Scalar | undefined): string => JSON.stringify([x, y]);

/** 列＝縱軸的值、欄＝橫軸的值；只有一個參數時只有一列。 */
export function buildGrid(trials: readonly Trial[], x: Axis, y: Axis | undefined): Cell[][] {
  const groups = new Map<string, number[]>();
  for (const { params, objective } of trials) {
    if (objective === null) continue;
    const at = key(params[x.path] as Scalar, y && params[y.path]);
    const group = groups.get(at);
    if (group) group.push(objective);
    else groups.set(at, [objective]);
  }
  const rows: (Scalar | undefined)[] = y ? y.values : [undefined];
  const cells = rows.map((v) =>
    x.values.map((u): Cell => {
      const found = groups.get(key(u, v)) ?? [];
      return { value: median(found), trials: found.length, around: null };
    }),
  );
  cells.forEach((row, r) =>
    row.forEach((cell, c) => {
      const near = [-1, 0, 1].flatMap((dr) => [-1, 0, 1].map((dc) => (dr === 0 && dc === 0 ? undefined : cells[r + dr]?.[c + dc]?.value)));
      cell.around = median(near.filter((v): v is number => typeof v === "number"));
    }),
  );
  return cells;
}

/** 顏色級數：正負各四級，以全圖最大的絕對值分級；0 或缺值為底色。 */
export function shade(value: number | null, largest: number): number {
  if (!value || largest <= 0) return 0;
  return Math.sign(value) * Math.min(4, Math.max(1, Math.ceil((Math.abs(value) / largest) * 4)));
}
