/** 直線類：趨勢線、射線、水平／垂直線、十字線、箭頭、平行通道、折線與手繪。 */
import { channelOffset } from "../../model/drawing/edit";
import { extendLine, type Pixel } from "../../model/drawing/geometry";
import { anchorHandles, area, handle, line, type Builder, type BuildInput } from "./common";
import { BODY, type Shape, type Stroke } from "./shapes";

const extension = ({ item }: BuildInput): [boolean, boolean] => [item.params?.extend_left ?? false, item.params?.extend_right ?? false];

export const trendLine: Builder = (input) => {
  const [a, b] = input.at as [Pixel, Pixel];
  const [from, to] = extendLine(a, b, ...extension(input), input.frame);
  return { shapes: [line(from, to, input.stroke)], handles: anchorHandles(input.at) };
};

/** 射線往第二點的方向延伸（可以朝左）。 */
export const ray: Builder = ({ at, stroke, frame }) => {
  const [a, b] = at as [Pixel, Pixel];
  const left = b.x < a.x;
  const [from, to] = extendLine(a, b, left, !left, frame);
  return { shapes: [line(from, to, stroke)], handles: anchorHandles(at) };
};

export const horizontalLine: Builder = ({ at, stroke, frame }) => {
  const [{ y }] = at as [Pixel];
  return { shapes: [line({ x: 0, y }, { x: frame.width, y }, stroke)], handles: anchorHandles(at) };
};

export const horizontalRay: Builder = ({ at, stroke, frame }) => {
  const [{ x, y }] = at as [Pixel];
  return { shapes: [line({ x, y }, { x: Math.max(x, frame.width), y }, stroke)], handles: anchorHandles(at) };
};

export const verticalLine: Builder = ({ at, stroke, frame }) => {
  const [{ x }] = at as [Pixel];
  return { shapes: [line({ x, y: 0 }, { x, y: frame.height }, stroke)], handles: anchorHandles(at) };
};

export const crossLine: Builder = (input) => ({
  shapes: [...horizontalLine(input).shapes, ...verticalLine(input).shapes],
  handles: anchorHandles(input.at),
});

/** 兩翼開口固定角度，長度隨線寬變大。 */
export function arrowHead(from: Pixel, to: Pixel, stroke: Stroke): Shape {
  const angle = Math.atan2(to.y - from.y, to.x - from.x);
  const size = 8 + stroke.width * 2;
  const wing = (turn: number): Pixel => ({ x: to.x - size * Math.cos(angle + turn), y: to.y - size * Math.sin(angle + turn) });
  return { kind: "path", points: [wing(0.45), to, wing(-0.45)], stroke: { ...stroke, dash: [] } };
}

export const arrow: Builder = ({ at, stroke }) => {
  const [a, b] = at as [Pixel, Pixel];
  const shapes: Shape[] = [line(a, b, stroke)];
  if (a.x !== b.x || a.y !== b.y) shapes.push(arrowHead(a, b, stroke));
  return { shapes, handles: anchorHandles(at) };
};

const down = (p: Pixel, dy: number): Pixel => ({ x: p.x, y: p.y + dy });
const middle = (a: Pixel, b: Pixel): Pixel => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });

export const parallelChannel: Builder = (input) => {
  const { at, stroke, fill, frame, points, item } = input;
  const [a, b] = at as [Pixel, Pixel];
  const offset = channelOffset(points, frame);
  const [from, to] = extendLine(a, b, ...extension(input), frame, Math.abs(offset));
  const shapes: Shape[] = [
    area([from, to, down(to, offset), down(from, offset)], fill),
    line(from, to, stroke),
    line(down(from, offset), down(to, offset), stroke),
  ];
  if (item.params?.middle_line ?? true) {
    shapes.push(line(down(from, offset / 2), down(to, offset / 2), { ...stroke, width: Math.max(1, stroke.width / 2), dash: [6, 4] }, true));
  }
  const center = middle(a, b);
  return {
    shapes,
    handles: [
      handle("a", a),
      handle("b", b),
      handle("a2", down(a, offset)),
      handle("b2", down(b, offset)),
      handle("near", center, "ns-resize"),
      handle("far", down(center, offset), "ns-resize"),
    ],
  };
};

export const polyline: Builder = ({ at, stroke }) => ({
  shapes: [{ kind: "path", points: at, stroke }],
  handles: anchorHandles(at),
});

/** 手繪不逐點調整：頭尾的把手只標示選取，拖它等於整條移動。 */
export const freehand: Builder = ({ at, stroke }) => ({
  shapes: [{ kind: "path", points: at, stroke, smooth: true }],
  handles: [at[0] as Pixel, at[at.length - 1] as Pixel].map((p) => handle(BODY, p)),
});
