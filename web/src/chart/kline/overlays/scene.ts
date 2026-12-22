/** 線條 → 圖形：依工具選用畫法；錨點還沒放齊時先畫已有的部分。 */
import type { DrawingItem } from "../../../data";
import type { DisplayPoint } from "../../model/drawing/drawings";
import type { Frame } from "../../model/drawing/geometry";
import { TOOLS } from "../../model/drawing/tools";
import type { DrawingTool } from "../../port";
import { ellipse, rectangle, triangle } from "./areas";
import { anchorHandles, styleOf, type Builder, type SceneData } from "./common";
import { fibChannel, fibExtension, fibRetracement } from "./fib";
import { arrow, crossLine, freehand, horizontalLine, horizontalRay, parallelChannel, polyline, ray, trendLine, verticalLine } from "./lines";
import { position } from "./position";
import { limitPrice, measure } from "./readouts";
import type { Scene } from "./shapes";
import { callout, priceLabel, text } from "./text";

const BUILDERS: Record<DrawingTool, Builder> = {
  trend_line: trendLine,
  ray,
  horizontal_line: horizontalLine,
  horizontal_ray: horizontalRay,
  vertical_line: verticalLine,
  cross_line: crossLine,
  arrow,
  parallel_channel: parallelChannel,
  rectangle,
  ellipse,
  triangle,
  polyline,
  brush: freehand,
  highlighter: freehand,
  fib_retracement: fibRetracement,
  fib_extension: fibExtension,
  fib_channel: fibChannel,
  long_position: position,
  short_position: position,
  text,
  callout,
  price_label: priceLabel,
  measure,
  limit_price: limitPrice,
};

export function buildScene(item: DrawingItem, points: readonly DisplayPoint[], frame: Frame, data: SceneData): Scene {
  const input = {
    item,
    points,
    frame,
    data,
    at: points.map((p) => ({ x: frame.x(p.dataIndex), y: frame.y(p.value) })),
    ...styleOf(item, data.palette),
  };
  if (points.length < (TOOLS[item.tool].points ?? 2)) {
    return { shapes: polyline(input).shapes, handles: anchorHandles(input.at) };
  }
  return BUILDERS[item.tool](input);
}
