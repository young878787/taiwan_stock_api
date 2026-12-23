import { describe, expect, it } from "vitest";

import type { DrawingItem } from "../../../../src/data";
import { distanceToSegment, extendLine, insidePolygon, simplify, simplifyTo, snapAngle } from "../../../../src/chart/model/drawing/geometry";
import { reorder, sortByLayer } from "../../../../src/chart/model/drawing/order";
import { frame } from "./drawing_support";

describe("像素幾何", () => {
  it.each(["linear", "log"] as const)("%s 座標往返不失真", (scale) => {
    const f = frame(scale);
    expect(f.y(200)).toBeCloseTo(0, 9);
    expect(f.y(100)).toBeCloseTo(400, 9);
    for (const value of [100, 137.77, 199]) expect(f.valueAt(f.y(value))).toBeCloseTo(value, 9);
    expect(f.indexAt(f.x(12.25))).toBeCloseTo(12.25, 9);
    expect(f.y(150)).toBeCloseTo(scale === "linear" ? 200 : 400 * (1 - Math.log2(1.5)), 9);
  });

  it("到線段的距離以端點為界", () => {
    expect(distanceToSegment({ x: 5, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBe(3);
    expect(distanceToSegment({ x: 14, y: 3 }, { x: 0, y: 0 }, { x: 10, y: 0 })).toBe(5);
  });

  it("多邊形內外", () => {
    const triangle = [{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 0, y: 10 }];
    expect(insidePolygon({ x: 2, y: 2 }, triangle)).toBe(true);
    expect(insidePolygon({ x: 8, y: 8 }, triangle)).toBe(false);
  });

  it("左右延伸看畫面方向，與畫的先後無關", () => {
    const [a, b] = [{ x: 100, y: 100 }, { x: 200, y: 200 }];
    const size = { width: 1000, height: 400 };
    const right = extendLine(a, b, false, true, size);
    expect(right[0]).toEqual(a);
    expect(right[1].y).toBeGreaterThanOrEqual(400);
    const reversed = extendLine(b, a, false, true, size);
    expect(reversed[1]).toEqual(a);
    expect(reversed[0]).toEqual(right[1]);
  });

  it("平行線一起延伸：離得最遠的那條也到得了畫面外", () => {
    const [, end] = extendLine({ x: 100, y: 100 }, { x: 200, y: 300 }, false, true, { width: 1000, height: 400 }, 250);
    expect(end.y - 250).toBeGreaterThanOrEqual(400);
  });

  it("Shift 吸附到水平、垂直、45 度", () => {
    const from = { x: 0, y: 0 };
    expect(snapAngle(from, { x: 100, y: 20 })).toEqual({ x: 100, y: 0 });
    expect(snapAngle(from, { x: 20, y: -100 })).toEqual({ x: 0, y: -100 });
    expect(snapAngle(from, { x: 100, y: -80 })).toEqual({ x: 100, y: -100 });
    expect(snapAngle(from, { x: 100, y: 5 }, true)).toEqual({ x: 100, y: 100 });
  });

  it("手繪簡化：直線只剩頭尾，轉折保留，上限以內", () => {
    const line = Array.from({ length: 50 }, (_, x) => ({ x, y: 2 * x }));
    expect(simplify(line, 0.6)).toEqual([line[0], line[49]]);
    const corner = [{ x: 0, y: 0 }, { x: 5, y: 0.1 }, { x: 10, y: 0 }, { x: 10, y: 10 }];
    expect(simplify(corner, 0.6)).toEqual([corner[0], corner[2], corner[3]]);
    const noisy = Array.from({ length: 3000 }, (_, x) => ({ x, y: (x % 2) * 5 }));
    const short = simplifyTo(noisy, 0.6, 500);
    expect(short.length).toBeLessThanOrEqual(500);
    expect([short[0], short.at(-1)]).toEqual([noisy[0], noisy[2999]]);
  });
});

describe("圖層順序", () => {
  const item = (id: string, z?: number): DrawingItem => ({
    id,
    tool: "horizontal_line",
    points: [{ time: "2026-06-01", price_raw: 1 }],
    created_mode: "raw",
    created_at: `2026-06-01T00:00:0${id}Z`,
    ...(z !== undefined && { z }),
  });
  const apply = (items: DrawingItem[], changes: Map<string, number>) =>
    items.map((i) => (changes.has(i.id) ? { ...i, z: changes.get(i.id) as number } : i));
  const ids = (items: DrawingItem[]) => sortByLayer(items).map((i) => i.id).join("");

  it("沒有 z 時依建立時間；與陣列順序無關", () => {
    expect(ids([item("3"), item("1"), item("2")])).toBe("123");
    expect(ids([item("1", 5), item("2"), item("3", -1)])).toBe("321");
  });

  it.each([
    ["front", "1", "2341"],
    ["back", "3", "3124"],
    ["forward", "2", "1324"],
    ["backward", "3", "1324"],
  ] as const)("%s", (move, id, expected) => {
    const items = ["1", "2", "3", "4"].map((i) => item(i));
    const changes = reorder(items, id, move);
    expect(ids(apply(items, changes))).toBe(expected);
  });

  it("移到最上、最下只改一條；已在該位置不改", () => {
    const items = ["1", "2", "3"].map((i) => item(i));
    expect(reorder(items, "1", "front").size).toBe(1);
    expect(reorder(items, "3", "front").size).toBe(0);
    expect(reorder(items, "9", "front").size).toBe(0);
  });

  it("z 已到契約上限時重新編號，順序仍正確", () => {
    const items = [item("1", 1_000_000), item("2", 1_000_000), item("3", 1_000_000)];
    const next = apply(items, reorder(items, "1", "front"));
    expect(ids(next)).toBe("231");
    next.forEach((i) => expect(Math.abs(i.z ?? 0)).toBeLessThanOrEqual(1_000_000));
  });
});
