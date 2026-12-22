/** 費波回撤、擴展、通道。回撤與擴展的各級價位以價格計算再換成像素，對數軸上才正確。 */
import { channelOffset } from "../../model/drawing/edit";
import type { DisplayPoint } from "../../model/drawing/drawings";
import { extendLine, type Pixel } from "../../model/drawing/geometry";
import { TOOLS } from "../../model/drawing/tools";
import { withAlpha } from "../theme";
import { anchorHandles, area, label, line, priceText, type Builder, type BuildInput } from "./common";
import type { Shape, Stroke } from "./shapes";

/** 沒指定顏色時各級的顏色：中間調，深淺底色上都看得清楚。 */
const LEVEL_COLORS = ["#7c8496", "#d9534f", "#e08a1e", "#3f9d5a", "#2a9d8f", "#3b82c4", "#7c8496", "#9a5fc7", "#c2538b"];

interface Level {
  ratio: number;
  color: string;
}

const levelsOf = ({ item }: BuildInput): Level[] =>
  [...(item.params?.levels ?? TOOLS[item.tool].levels ?? [])].sort((a, b) => a - b).map((ratio, i) => ({
    ratio,
    color: item.style?.color ?? (LEVEL_COLORS[i % LEVEL_COLORS.length] as string),
  }));

const bandFill = ({ item }: BuildInput, color: string): string => item.style?.fill ?? withAlpha(color.slice(0, 7), "1c");
const helper = (stroke: Stroke): Stroke => ({ ...stroke, width: 1, dash: [4, 4] });

/** 水平各級：色帶、線、左側標比例與價格。 */
function levelShapes(input: BuildInput, valueAt: (ratio: number) => number, a: Pixel, b: Pixel): Shape[] {
  const { frame, stroke, item, fontSize } = input;
  const left = item.params?.extend_left ? 0 : Math.min(a.x, b.x);
  const right = item.params?.extend_right ? frame.width : Math.max(a.x, b.x);
  const rows = levelsOf(input)
    .map((level) => ({ ...level, value: valueAt(level.ratio) }))
    // 擴展往下可能算出負價
    .filter((level) => level.value > 0)
    .map((level) => ({ ...level, y: frame.y(level.value) }));
  const bands = rows.slice(1).map((row, i): Shape => {
    const from = rows[i] as (typeof rows)[number];
    const corners = [{ x: left, y: from.y }, { x: right, y: from.y }, { x: right, y: row.y }, { x: left, y: row.y }];
    return { ...area(corners, bandFill(input, row.color)), inert: true };
  });
  const lines = rows.map((row) => line({ x: left, y: row.y }, { x: right, y: row.y }, { ...stroke, color: row.color }));
  const labels = rows.map((row) => {
    const text = `${Number(row.ratio.toFixed(3))}（${priceText(row.value)}）`;
    // 左側放不下時改放在線內
    const shape = label({ x: left, y: row.y }, [text], { color: row.color, size: fontSize, align: "right", baseline: "middle", inert: true });
    return shape.x >= 0 || left + shape.width < 0 ? shape : { ...shape, x: Math.max(0, left), y: row.y - shape.height };
  });
  return [...bands, ...lines, ...labels];
}

/** 0 在第二點、1 在第一點（回撤由趨勢終點往回量）。 */
export const fibRetracement: Builder = (input) => {
  const [a, b] = input.at as [Pixel, Pixel];
  const [from, to] = input.points as [DisplayPoint, DisplayPoint];
  return {
    shapes: [
      ...levelShapes(input, (ratio) => to.value + (from.value - to.value) * ratio, a, b),
      line(a, b, helper(input.stroke)),
    ],
    handles: anchorHandles(input.at),
  };
};

/** 由第三點起，往第一段（第一點→第二點）的方向投射。 */
export const fibExtension: Builder = (input) => {
  const [a, b, c] = input.at as [Pixel, Pixel, Pixel];
  const [from, to, start] = input.points as [DisplayPoint, DisplayPoint, DisplayPoint];
  return {
    shapes: [
      ...levelShapes(input, (ratio) => start.value + (to.value - from.value) * ratio, { x: Math.min(b.x, c.x), y: b.y }, { x: Math.max(b.x, c.x), y: c.y }),
      line(a, b, helper(input.stroke)),
      line(b, c, helper(input.stroke)),
    ],
    handles: anchorHandles(input.at),
  };
};

/** 第一條邊為 0、第三點所在的平行線為 1；各級在畫面上等比例平行。 */
export const fibChannel: Builder = (input) => {
  const { at, frame, points, stroke, item, fontSize } = input;
  const [a, b] = at as [Pixel, Pixel];
  const offset = channelOffset(points, frame);
  const levels = levelsOf(input);
  const spread = Math.max(0, ...levels.map(({ ratio }) => Math.abs(ratio * offset)));
  const [from, to] = extendLine(a, b, item.params?.extend_left ?? false, item.params?.extend_right ?? false, frame, spread);
  const shift = (p: Pixel, ratio: number): Pixel => ({ x: p.x, y: p.y + offset * ratio });
  const bands = levels.slice(1).map((level, i): Shape => {
    const before = (levels[i] as Level).ratio;
    const band = [shift(from, before), shift(to, before), shift(to, level.ratio), shift(from, level.ratio)];
    return { ...area(band, bandFill(input, level.color)), inert: true };
  });
  const start = from.x <= to.x ? from : to;
  return {
    shapes: [
      ...bands,
      ...levels.map((level) => line(shift(from, level.ratio), shift(to, level.ratio), { ...stroke, color: level.color })),
      ...levels.map((level) =>
        label(shift({ x: Math.max(start.x, 0), y: start.y }, level.ratio), [String(Number(level.ratio.toFixed(3)))], {
          color: level.color,
          size: fontSize,
          align: start.x > 40 ? "right" : "left",
          baseline: "middle",
          inert: true,
        }),
      ),
    ],
    handles: anchorHandles(at),
  };
};
