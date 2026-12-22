/**
 * 線條的資料模型（drawing.schema.json）。正本永遠是「原始價＋交易日」（D7）；
 * 畫面位置（第幾根、顯示價）每次由正本推得，只有使用者實際移動的點才換回正本。
 */
import { forwardToRaw, rawToForward, type AdjustEvent, type DrawingItem, type DrawingPoint } from "../../../data";
import type { AdjustView, ChartInterval, DrawingOptions, DrawingPatch, DrawingTool } from "../../port";
import { snapToTick, type TickRule } from "../ticks";
import type { Timeline } from "../timeline";

export interface AnchorContext {
  timeline: Timeline;
  interval: ChartInterval;
  adjust: AdjustView;
  events: readonly AdjustEvent[];
  tickRule: TickRule;
}

/** 畫面上的點：第幾根＋顯示價。 */
export interface DisplayPoint {
  dataIndex: number;
  value: number;
}

export const MAX_ITEMS = 500;
export const DEFAULT_LEVELS: readonly number[] = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
export const DEFAULT_TEXT = "文字";
export const DEFAULT_QTY_LOTS = 1;

const POINTS: Partial<Record<DrawingTool, number>> = {
  trend_line: 2,
  horizontal_line: 1,
  ray: 2,
  parallel_channel: 3,
  fib_retracement: 2,
  rectangle: 2,
  text: 1,
  long_position: 3,
  short_position: 3,
};

export const pointCount = (tool: DrawingTool): number => POINTS[tool] ?? 0;
export const isPosition = (tool: DrawingTool): boolean => tool === "long_position" || tool === "short_position";

export const displayPrice = (priceRaw: number, time: string, ctx: AnchorContext): number =>
  ctx.adjust === "forward" ? rawToForward(priceRaw, time, ctx.events) : priceRaw;

export const toDisplay = (points: readonly DrawingPoint[], ctx: AnchorContext): DisplayPoint[] =>
  points.map((p) => ({ dataIndex: ctx.timeline.indexOf(p.time), value: displayPrice(p.price_raw, p.time, ctx) }));

const rawPrice = (value: number, time: string, ctx: AnchorContext): number => {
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
  let entryDate: string | null = original?.[0]?.time ?? null;
  return placed.map((point, i) => {
    const before = baseline?.[i];
    const kept = original?.[i];
    const sameBar = before?.dataIndex === point.dataIndex;
    const sameValue = before !== undefined && Math.abs(point.value - before.value) <= 1e-9 * Math.max(1, before.value);
    if (kept && sameBar && sameValue) return kept;

    const time = kept && sameBar && ctx.interval === "1d" ? kept.time : ctx.timeline.dateAt(point.dataIndex);
    if (i === 0) entryDate = time;
    const raw = rawPrice(point.value, time, ctx);
    return { time, price_raw: isPosition(tool) ? snapToTick(raw, ctx.tickRule, entryDate ?? time) : raw };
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
  if (tool === "text") item.text = options.text || DEFAULT_TEXT;
  if (tool === "fib_retracement") item.params = { levels: [...(options.levels ?? DEFAULT_LEVELS)] };
  if (isPosition(tool)) item.params = { qty_lots: options.qtyLots ?? DEFAULT_QTY_LOTS };
  return item;
}

export function patchItem(item: DrawingItem, patch: DrawingPatch, now: () => string = isoNow): DrawingItem {
  const next: DrawingItem = { ...item, updated_at: now() };
  if (patch.style) next.style = { ...item.style, ...patch.style };
  if (patch.text !== undefined && item.tool === "text") next.text = patch.text;
  if (patch.locked !== undefined) next.locked = patch.locked;
  if (patch.visible !== undefined) next.visible = patch.visible;
  if (patch.levels && item.tool === "fib_retracement") next.params = { ...item.params, levels: [...patch.levels] };
  if (patch.qtyLots !== undefined && isPosition(item.tool)) next.params = { ...item.params, qty_lots: patch.qtyLots };
  return next;
}

/** 依契約檢查一個線條；合法時為 null。 */
export function itemProblem(item: DrawingItem): string | null {
  const count = POINTS[item.tool];
  if (count === undefined) return `目前版本不支援的繪圖工具：${item.tool}`;
  if (item.points.length !== count) return `${item.tool} 需要 ${count} 個錨點，實際 ${item.points.length} 個`;
  if (item.points.some((p) => !(p.price_raw > 0) || !/^\d{4}-\d{2}-\d{2}$/.test(p.time))) return "錨點的日期或價格不合法";
  if (item.tool === "text" && item.text === undefined) return "text 線條缺少文字";
  const qty = item.params?.qty_lots;
  if (qty !== undefined && !(qty > 0)) return "張數必須大於 0";
  return null;
}
