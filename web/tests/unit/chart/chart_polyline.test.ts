import { expect, test } from "vitest";

import { strokeLine } from "../../../src/chart/kline/extras/polyline";

test("前一筆留下的虛線不影響籌碼與比較的折線", () => {
  let dash = [4, 4];
  const drawn: number[][] = [];
  const noop = () => undefined;
  const ctx = { setLineDash: (next: number[]) => (dash = next), stroke: () => drawn.push(dash), beginPath: noop, moveTo: noop, lineTo: noop };
  strokeLine(ctx as unknown as CanvasRenderingContext2D, [[{ x: 0, y: 0 }, { x: 1, y: 1 }]], "#000000", 1);
  expect(drawn).toEqual([[]]);
});
