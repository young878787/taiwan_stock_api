/** 面積類：矩形、橢圓、三角形。 */
import type { Pixel } from "../../model/drawing/geometry";
import { anchorHandles, area, corners, handle, type Builder } from "./common";
import type { Handle } from "./shapes";

/** 四角與四邊的把手；鍵的意義見 model/drawing/edit.ts 的 dragBox。 */
export function boxHandles(a: Pixel, b: Pixel): Handle[] {
  const [mx, my] = [(a.x + b.x) / 2, (a.y + b.y) / 2];
  const falling = (b.x - a.x) * (b.y - a.y) >= 0;
  const [same, cross] = falling ? ["nwse-resize", "nesw-resize"] : ["nesw-resize", "nwse-resize"];
  return [
    handle("x0y0", a, same),
    handle("x1y1", b, same),
    handle("x1y0", { x: b.x, y: a.y }, cross),
    handle("x0y1", { x: a.x, y: b.y }, cross),
    handle("x0", { x: a.x, y: my }, "ew-resize"),
    handle("x1", { x: b.x, y: my }, "ew-resize"),
    handle("y0", { x: mx, y: a.y }, "ns-resize"),
    handle("y1", { x: mx, y: b.y }, "ns-resize"),
  ];
}

export const rectangle: Builder = ({ at, stroke, fill }) => {
  const [a, b] = at as [Pixel, Pixel];
  return { shapes: [area(corners(a, b), fill, stroke)], handles: boxHandles(a, b) };
};

export const ellipse: Builder = ({ at, stroke, fill }) => {
  const [a, b] = at as [Pixel, Pixel];
  const center = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
  return {
    shapes: [{ kind: "ellipse", center, rx: Math.abs(a.x - b.x) / 2, ry: Math.abs(a.y - b.y) / 2, stroke, fill }],
    handles: boxHandles(a, b),
  };
};

export const triangle: Builder = ({ at, stroke, fill }) => ({ shapes: [area(at, fill, stroke)], handles: anchorHandles(at) });
