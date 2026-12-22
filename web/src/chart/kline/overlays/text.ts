/** 文字、標註框、價格標籤。 */
import { displayPrice } from "../../model/drawing/drawings";
import { DEFAULT_TEXT } from "../../model/drawing/drawings";
import type { Pixel } from "../../model/drawing/geometry";
import type { DrawingPoint } from "../../../data";
import { anchorHandles, area, label, priceText, type Builder, type BuildInput } from "./common";
import type { TextShape } from "./shapes";

const TEXT_SIZE = 14;

const linesOf = ({ item }: BuildInput): string[] => (item.text || DEFAULT_TEXT).split("\n");
const sizeOf = ({ item }: BuildInput): number => item.style?.font_size ?? TEXT_SIZE;

/** 指定填色時才有底色；錨點在文字框左緣中間。 */
export const text: Builder = (input) => {
  const [at] = input.at as [Pixel];
  const { fill, color } = input.item.style ?? {};
  return {
    shapes: [
      label({ x: at.x + 8, y: at.y }, linesOf(input), {
        color: color ?? input.stroke.color,
        size: sizeOf(input),
        baseline: "middle",
        ...(fill && { background: fill }),
      }),
    ],
    handles: anchorHandles(input.at),
  };
};

/** 由文字框指向 tip 的尖角：底邊放在離 tip 最近的那一側。 */
function pointer(box: TextShape, tip: Pixel): Pixel[] {
  const [cx, cy] = [box.x + box.width / 2, box.y + box.height / 2];
  const [dx, dy] = [tip.x - cx, tip.y - cy];
  const base = Math.min(8, box.height / 3);
  // 尖角底邊略縮進框內，和外框相接處才沒有縫
  if (Math.abs(dy) * box.width >= Math.abs(dx) * box.height) {
    const y = dy > 0 ? box.y + box.height - 1 : box.y + 1;
    return [{ x: cx - base, y }, tip, { x: cx + base, y }];
  }
  const x = dx > 0 ? box.x + box.width - 1 : box.x + 1;
  return [{ x, y: cy - base }, tip, { x, y: cy + base }];
}

/** 第一點為指到的位置，第二點為文字框中心。 */
export const callout: Builder = (input) => {
  const [tip, center] = input.at as [Pixel, Pixel];
  const { palette } = input.data;
  const background = input.item.style?.fill ?? palette.background;
  const box = label(center, linesOf(input), {
    color: palette.text,
    size: sizeOf(input),
    align: "center",
    baseline: "middle",
    background,
    border: input.stroke,
  });
  const covered = tip.x >= box.x && tip.x <= box.x + box.width && tip.y >= box.y && tip.y <= box.y + box.height;
  return {
    shapes: covered ? [box] : [area(pointer(box, tip), input.stroke.color), box],
    handles: anchorHandles(input.at),
  };
};

/** 標示該點的價格（與價格軸同一口徑：前復權檢視顯示復權後的價格）。 */
export const priceLabel: Builder = (input) => {
  const { at, item, data, stroke, fontSize } = input;
  const [tip] = at as [Pixel];
  const [point] = item.points as [DrawingPoint];
  const box = label({ x: tip.x + 14, y: tip.y - 14 }, [priceText(displayPrice(point.price_raw, point.time, data.anchor))], {
    color: data.palette.background,
    size: fontSize,
    background: stroke.color,
    baseline: "bottom",
  });
  const y = box.y + box.height;
  return {
    shapes: [area([tip, { x: box.x + 2, y: y - 6 }, { x: box.x + 14, y: y - 1 }], stroke.color), box],
    handles: anchorHandles(at),
  };
};
