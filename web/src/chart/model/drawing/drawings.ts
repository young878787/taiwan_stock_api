/**
 * 線條的資料模型（drawing.schema.json）。正本永遠是「原始價＋交易日」（D7）；
 * 畫面位置（第幾根、顯示價）每次由正本推得，只有使用者實際移動的點才換回正本。
 */
import { forwardToRaw, rawToForward, type AdjustEvent, type DrawingItem, type DrawingPoint } from "../../../data";
import type { AdjustView, ChartInterval, DrawingOptions, DrawingPatch, DrawingTool } from "../../port";
import { snapToTick, type TickRule } from "../ticks";
import type { Timeline } from "../timeline";
import { hasText, isFreehand, isPosition, MAX_POINTS, TOOLS } from "./tools";

export interface AnchorContext {
  timeline: Timeline;
  interval: ChartInterval;
  adjust: AdjustView;
  events: readonly AdjustEvent[];
  tickRule: TickRule;
  /** 日 K 的時間軸：週、月圖換算手繪的非整根位置用；省略時同 timeline。 */
  daily?: Timeline;
  /** 週、月桶走完後的日期；重播中未完成的那根要用它，畫在桶內後面幾天的點才不會位移。省略時同 timeline。 */
  bucketDate?: (index: number) => string;
}

/** 畫面上的點：第幾根（手繪可為小數）＋顯示價。 */
export interface DisplayPoint {
  dataIndex: number;
  value: number;
}

export const MAX_ITEMS = 500;
export const DEFAULT_TEXT = "文字";
export const DEFAULT_QTY_LOTS = 1;

export const pointCount = (tool: DrawingTool): number => TOOLS[tool].points ?? 0;

export const displayPrice = (priceRaw: number, time: string, ctx: AnchorContext): number =>
  ctx.adjust === "forward" ? rawToForward(priceRaw, time, ctx.events) : priceRaw;

/** 第 bucket 根（週、月）涵蓋日 K 的第幾根到第幾根；範圍外同樣外插。 */
function daySpan(bucket: number, ctx: AnchorContext, daily: Timeline): [number, number] {
  const dateAt = ctx.bucketDate ?? ctx.timeline.dateAt;
  const last = daily.indexOf(dateAt(bucket));
  return [Math.min(last, daily.indexOf(dateAt(bucket - 1)) + 1), last];
}

/** 手繪點的位置：週、月圖上依該日在桶內的次序攤開，切換週期不會擠成一直線。 */
function freehandIndex({ time, offset = 0 }: DrawingPoint, ctx: AnchorContext): number {
  if (ctx.interval === "1d") return ctx.timeline.indexOf(time) + offset;
  const daily = ctx.daily ?? ctx.timeline;
  const bucket = ctx.timeline.indexOf(time);
  const [first, last] = daySpan(bucket, ctx, daily);
  return bucket - 0.5 + (daily.indexOf(time) + offset - first + 0.5) / (last - first + 1);
}

function freehandTime(index: number, ctx: AnchorContext): Pick<DrawingPoint, "time" | "offset"> {
  const daily = (ctx.interval === "1d" ? undefined : ctx.daily) ?? ctx.timeline;
  let position = index;
  if (ctx.interval !== "1d") {
    const bucket = Math.round(index);
    const [first, last] = daySpan(bucket, ctx, daily);
    position = first - 0.5 + (index - bucket + 0.5) * (last - first + 1);
  }
  const day = Math.round(position);
  const offset = Math.round((position - day) * 1000) / 1000;
  return { time: daily.dateAt(day), ...(offset !== 0 && { offset }) };
}

/** 部位的停利、停損是「進場日基準」的價格，三個點都用進場日的因子換算。 */
const priceDate = (tool: DrawingTool | undefined, points: readonly DrawingPoint[], i: number): string =>
  ((tool !== undefined && isPosition(tool) ? points[0] : points[i]) as DrawingPoint).time;

export const toDisplay = (points: readonly DrawingPoint[], ctx: AnchorContext, tool?: DrawingTool): DisplayPoint[] =>
  points.map((p, i) => ({
    dataIndex: tool !== undefined && isFreehand(tool) ? freehandIndex(p, ctx) : ctx.timeline.indexOf(p.time),
    value: displayPrice(p.price_raw, priceDate(tool, points, i), ctx),
  }));

export const rawPrice = (value: number, time: string, ctx: AnchorContext): number => {
  const raw = ctx.adjust === "forward" ? forwardToRaw(value, time, ctx.events) : value;
  return Math.max(0.01, Math.round(raw * 10_000) / 10_000);
};

/**
 * 畫面點 → 正本。baseline 是拖動前畫上去的位置、original 是當時的正本；
 * 兩者都有且位置沒變的點沿用原值（不因換算往返而漂移）。
 * 移動過的點：日期取該根 K 棒（週、月圖即該桶日期）；日 K 只有上下移動時保留原日期。
 * 部位工具的價格吸附到進場日的升降單位。
 */
export function fromDisplay(
  tool: DrawingTool,
  placed: readonly DisplayPoint[],
  baseline: readonly DisplayPoint[] | null,
  original: readonly DrawingPoint[] | null,
  ctx: AnchorContext,
): DrawingPoint[] {
  const position = isPosition(tool);
  const freehand = isFreehand(tool);
  let entryDate: string | null = null;
  return placed.map((point, i) => {
    const before = baseline?.[i];
    const kept = original?.[i];
    const sameBar = before !== undefined && Math.abs(before.dataIndex - point.dataIndex) < 1e-9;
    const sameValue = before !== undefined && Math.abs(point.value - before.value) <= 1e-9 * Math.max(1, before.value);
    // 進場日換了，停利、停損的換算基準也跟著換
    const sameBasis = !position || i === 0 || entryDate === original?.[0]?.time;
    if (kept && sameBar && sameValue && sameBasis) {
      if (i === 0) entryDate = kept.time;
      return kept;
    }
    const at = freehand
      ? freehandTime(point.dataIndex, ctx)
      : { time: kept && sameBar && ctx.interval === "1d" ? kept.time : ctx.timeline.dateAt(point.dataIndex) };
    if (i === 0) entryDate = at.time;
    if (!position) return { ...at, price_raw: rawPrice(point.value, at.time, ctx) };
    const basis = entryDate ?? at.time;
    return { ...at, price_raw: snapToTick(rawPrice(point.value, basis, ctx), ctx.tickRule, basis) };
  });
}

/** 非安全內容（區網 http）沒有 crypto.randomUUID，以 getRandomValues 組 v4。 */
export function uuid(source: Pick<Crypto, "getRandomValues"> = crypto): string {
  const bytes = source.getRandomValues(new Uint8Array(16));
  bytes[6] = ((bytes[6] as number) & 0x0f) | 0x40;
  bytes[8] = ((bytes[8] as number) & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

const isoNow = (): string => new Date().toISOString();

export function createItem(
  tool: DrawingTool,
  points: DrawingPoint[],
  options: DrawingOptions,
  adjust: AdjustView,
  now: () => string = isoNow,
): DrawingItem {
  const item: DrawingItem = {
    id: uuid(),
    tool,
    points,
    created_mode: adjust === "forward" ? "forward" : "raw",
    created_at: now(),
  };
  if (options.style) item.style = { ...options.style };
  if (hasText(tool)) item.text = options.text || DEFAULT_TEXT;
  const params = paramsOf(tool, options);
  if (TOOLS[tool].levels) params.levels ??= [...TOOLS[tool].levels];
  if (isPosition(tool)) params.qty_lots ??= DEFAULT_QTY_LOTS;
  if (Object.keys(params).length > 0) item.params = params;
  return item;
}

type Params = NonNullable<DrawingItem["params"]>;

/** 介面選項 → 契約 params；該工具用不到的一律忽略。 */
function paramsOf(tool: DrawingTool, options: Omit<DrawingOptions, "style" | "text">): Params {
  const { levels, qtyLots, extendLeft, extendRight, middleLine } = options;
  const { extend, levels: preset } = TOOLS[tool];
  return {
    ...(preset && levels && { levels: [...levels] as Params["levels"] }),
    ...(isPosition(tool) && qtyLots !== undefined && { qty_lots: qtyLots }),
    ...(extend && extendLeft !== undefined && { extend_left: extendLeft }),
    ...(extend && extendRight !== undefined && { extend_right: extendRight }),
    ...(tool === "parallel_channel" && middleLine !== undefined && { middle_line: middleLine }),
  };
}

export function patchItem(item: DrawingItem, patch: DrawingPatch, now: () => string = isoNow): DrawingItem {
  const next: DrawingItem = { ...item, updated_at: now() };
  if (patch.style) next.style = { ...item.style, ...patch.style };
  if (patch.text !== undefined && hasText(item.tool)) next.text = patch.text;
  if (patch.locked !== undefined) next.locked = patch.locked;
  if (patch.visible !== undefined) next.visible = patch.visible;
  const params = paramsOf(item.tool, patch);
  if (Object.keys(params).length > 0) next.params = { ...item.params, ...params };
  return next;
}

/** 依契約檢查一個線條；合法時為 null。 */
export function itemProblem(item: DrawingItem): string | null {
  const spec = TOOLS[item.tool] as (typeof TOOLS)[DrawingTool] | undefined;
  if (!spec) return `目前版本不支援的繪圖工具：${item.tool}`;
  const count = item.points.length;
  if (spec.points !== null && count !== spec.points) return `${item.tool} 需要 ${spec.points} 個錨點，實際 ${count} 個`;
  if (spec.points === null && (count < 2 || count > MAX_POINTS)) return `${item.tool} 需要 2～${MAX_POINTS} 個錨點，實際 ${count} 個`;
  if (item.points.some((p) => !(p.price_raw > 0) || !/^\d{4}-\d{2}-\d{2}$/.test(p.time))) return "錨點的日期或價格不合法";
  if (hasText(item.tool) && item.text === undefined) return `${item.tool} 線條缺少文字`;
  const qty = item.params?.qty_lots;
  if (qty !== undefined && !(qty > 0)) return "張數必須大於 0";
  return null;
}
