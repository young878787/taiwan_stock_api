/** 拖動、放置的位置計算：一律輸入畫面點、輸出畫面點，換回正本由 fromDisplay 負責。 */
import type { ChartBar, DrawingTool, MagnetMode } from "../../port";
import type { DisplayPoint } from "./drawings";
import { distance, lineY, snapAngle, type Frame, type Pixel } from "./geometry";
import { isFreehand, isPosition, TOOLS } from "./tools";

const at = (points: readonly DisplayPoint[], i: number): DisplayPoint => points[i] as DisplayPoint;
const pixel = (p: DisplayPoint, frame: Frame): Pixel => ({ x: frame.x(p.dataIndex), y: frame.y(p.value) });

/** 弱磁吸：離開高低收這麼近才吸附（像素）。 */
const WEAK_REACH = 12;

/** 吸附到該根最接近的開高低收。 */
export function magnet(value: number, bar: ChartBar | undefined, mode: MagnetMode, frame: Frame): number {
  if (mode === "off" || !bar) return value;
  const y = frame.y(value);
  const gap = (price: number) => Math.abs(frame.y(price) - y);
  const nearest = [bar.open, bar.high, bar.low, bar.close].reduce((best, price) => (gap(price) < gap(best) ? price : best));
  return mode === "strong" || gap(nearest) <= WEAK_REACH ? nearest : value;
}

export interface SnapOptions {
  mode: MagnetMode;
  bars: readonly ChartBar[];
  /** 按住 Shift 時的參考點。 */
  anchor?: DisplayPoint | undefined;
  /** 只取 45 度（方框類）。 */
  diagonal?: boolean;
}

/** 游標 → 畫面點：落在整根上，依 Shift 與磁吸調整。 */
export function snapPoint(cursor: Pixel, frame: Frame, { mode, bars, anchor, diagonal }: SnapOptions): DisplayPoint {
  const dataIndex = Math.round(frame.indexAt(cursor.x));
  if (anchor) {
    // 先落到整根再算角度，45 度線才會剛好通過該根
    const from = pixel(anchor, frame);
    const snapped = snapAngle(from, { x: frame.x(dataIndex), y: cursor.y }, diagonal);
    if (snapped.x === from.x) return { dataIndex: anchor.dataIndex, value: frame.valueAt(cursor.y) };
    return { dataIndex, value: snapped.y === from.y ? anchor.value : frame.valueAt(snapped.y) };
  }
  return { dataIndex, value: magnet(frame.valueAt(cursor.y), bars[dataIndex], mode, frame) };
}

/** 整條平移。dx、dy 為像素；非手繪工具以整根為單位。 */
export function translate(tool: DrawingTool, points: readonly DisplayPoint[], dx: number, dy: number, frame: Frame): DisplayPoint[] {
  const bars = dx / frame.barSpace;
  const shift = isFreehand(tool) ? bars : Math.round(bars);
  return points.map((p) => ({
    dataIndex: p.dataIndex + shift,
    // 以像素平移：對數軸上形狀不變
    value: dy === 0 ? p.value : frame.valueAt(frame.y(p.value) + dy),
  }));
}

/** 平行通道第三點到第一條邊的垂直距離（像素）。 */
export function channelOffset(points: readonly DisplayPoint[], frame: Frame): number {
  const [a, b, c] = [0, 1, 2].map((i) => pixel(at(points, i), frame)) as [Pixel, Pixel, Pixel];
  return c.y - lineY(a, b, c.x);
}

/** 改動第一條邊後，把第三點放回同樣的寬度。 */
function withOffset(a: DisplayPoint, b: DisplayPoint, c: DisplayPoint, offset: number, frame: Frame): DisplayPoint[] {
  const y = lineY(pixel(a, frame), pixel(b, frame), frame.x(c.dataIndex)) + offset;
  return [a, b, { dataIndex: c.dataIndex, value: frame.valueAt(y) }];
}

/** 通道把手：a、b 為第一條邊的兩端，a2、b2 為對邊的兩端，near、far 為兩邊的中點。 */
function dragChannel(points: readonly DisplayPoint[], key: string, to: DisplayPoint, frame: Frame): DisplayPoint[] {
  const [a, b, c] = [at(points, 0), at(points, 1), at(points, 2)];
  const offset = channelOffset(points, frame);
  const y = frame.y(to.value);
  const moved = { dataIndex: to.dataIndex, value: key.endsWith("2") ? frame.valueAt(y - offset) : to.value };
  if (key.startsWith("a")) return withOffset(moved, b, c, offset, frame);
  if (key.startsWith("b")) return withOffset(a, moved, c, offset, frame);
  const middle = (frame.y(a.value) + frame.y(b.value)) / 2;
  if (key === "far") return withOffset(a, b, c, y - middle, frame);
  const dy = y - middle;
  const [a1, b1] = [a, b].map((p) => ({ ...p, value: frame.valueAt(frame.y(p.value) + dy) })) as [DisplayPoint, DisplayPoint];
  return withOffset(a1, b1, c, offset - dy, frame);
}

/** 部位把手：進場、停利、停損、右緣各自移動，互不越過；gap 為一檔的顯示價差。 */
function dragPosition(tool: DrawingTool, points: readonly DisplayPoint[], key: string, to: DisplayPoint, gap: number): DisplayPoint[] {
  const [entry, target, stop] = [at(points, 0), at(points, 1), at(points, 2)];
  const long = tool === "long_position";
  const above = (limit: number, value: number) => Math.max(limit + gap, value);
  const below = (limit: number, value: number) => Math.min(limit - gap, value);
  const right = target.dataIndex;
  switch (key) {
    case "entry": {
      const [low, high] = long ? [stop.value, target.value] : [target.value, stop.value];
      const value = Math.max(low + gap, Math.min(high - gap, to.value));
      return [{ dataIndex: Math.min(right - 1, to.dataIndex), value }, target, stop];
    }
    case "target":
      return [entry, { ...target, value: (long ? above : below)(entry.value, to.value) }, stop];
    case "stop":
      return [entry, target, { ...stop, value: (long ? below : above)(entry.value, to.value) }];
    default: {
      const dataIndex = Math.max(entry.dataIndex + 1, to.dataIndex);
      return [entry, { ...target, dataIndex }, { ...stop, dataIndex }];
    }
  }
}

/** 方框把手：鍵由 x0／x1（哪一點的日期）與 y0／y1（哪一點的價格）組成。 */
function dragBox(points: readonly DisplayPoint[], key: string, to: DisplayPoint): DisplayPoint[] {
  return points.map((p, i) => ({
    dataIndex: key.includes(`x${i}`) ? to.dataIndex : p.dataIndex,
    value: key.includes(`y${i}`) ? to.value : p.value,
  }));
}

/** 拖動把手；一般工具的鍵為錨點序號。 */
export function dragHandle(
  tool: DrawingTool,
  points: readonly DisplayPoint[],
  key: string,
  to: DisplayPoint,
  frame: Frame,
  gap: number,
): DisplayPoint[] {
  if (isPosition(tool)) return dragPosition(tool, points, key, to, gap);
  if (tool === "parallel_channel") return dragChannel(points, key, to, frame);
  if (TOOLS[tool].box) return dragBox(points, key, to);
  return points.map((p, i) => (String(i) === key ? to : p));
}

/** 拖把手按住 Shift 時的參考點（另一端）；不適用時為 undefined。 */
export function shiftAnchor(tool: DrawingTool, points: readonly DisplayPoint[], key: string): DisplayPoint | undefined {
  if (TOOLS[tool].box) {
    const [, x, y] = /^x([01])y([01])$/.exec(key) ?? [];
    return x === undefined ? undefined : { dataIndex: at(points, 1 - Number(x)).dataIndex, value: at(points, 1 - Number(y)).value };
  }
  if (tool === "parallel_channel") return { a: points[1], b: points[0] }[key];
  const i = Number(key);
  return isPosition(tool) || !Number.isInteger(i) ? undefined : (points[i - 1] ?? points[i + 1]);
}

const ATR_DAYS = 14;

/**
 * 部位的預設大小：停損距離取近期平均日振幅的 1.5 倍（不小於可見高度的 6%、不大於 15%，把手才好拖），
 * 停利為停損的兩倍；寬度約可見根數的 1/5。
 */
export function defaultPosition(tool: DrawingTool, entry: DisplayPoint, bars: readonly ChartBar[], frame: Frame, gap: number): DisplayPoint[] {
  const visible = Math.abs(frame.valueAt(0) - frame.valueAt(frame.height));
  const end = Math.min(bars.length, Math.max(1, entry.dataIndex + 1));
  const recent = bars.slice(Math.max(0, end - ATR_DAYS), end);
  const range = recent.reduce((sum, bar) => sum + bar.high - bar.low, 0) / Math.max(1, recent.length);
  const risk = Math.max(3 * gap, Math.min(0.15 * visible, Math.max(0.06 * visible, 1.5 * range)));
  const direction = tool === "long_position" ? 1 : -1;
  const dataIndex = entry.dataIndex + Math.max(3, Math.round(frame.width / frame.barSpace / 5));
  // 低價股的空單停利不得跌破 0
  const floor = (value: number) => Math.max(gap, value);
  return [
    entry,
    { dataIndex, value: floor(entry.value + direction * 2 * risk) },
    { dataIndex, value: floor(entry.value - direction * risk) },
  ];
}

export const samePlace = (a: DisplayPoint, b: DisplayPoint, frame: Frame, pixels: number): boolean =>
  distance(pixel(a, frame), pixel(b, frame)) < pixels;
