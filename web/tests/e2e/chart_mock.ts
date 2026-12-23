/** 離線的假 API：meta、KBR1 分塊、線條存取；附開頁與讀圖表狀態的小工具。 */
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, type Page, type Route } from "@playwright/test";

import type { DrawingItem, DrawingOpResult, DrawingOpsRequest, DrawingOpsResponse, DrawingSet, LiveQuotesResponse, SymbolMeta } from "../../src/data";

const LIVE_OFF: LiveQuotesResponse = { schema_version: 1, status: { state: "off", reason: null, as_of: null, delay_s: null }, quotes: [] };

export const REPO = fileURLToPath(new URL("../../../", import.meta.url));

interface Bar {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface Dataset {
  symbol: string;
  hist: Bar[];
  tail: Bar[];
  events: SymbolMeta["adjust_events"];
  /** 省略時為 stock。 */
  tickRule?: SymbolMeta["tick_rule"];
}

const DAY = 86_400_000;
const toDays = (iso: string) => Date.parse(`${iso}T00:00:00Z`) / DAY;

/** 固定種子的隨機漫步（只有平日）。 */
function walk(count: number, start: string): Bar[] {
  let seed = 7;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  const bars: Bar[] = [];
  let close = 100;
  for (let day = toDays(start); bars.length < count; day++) {
    const weekday = new Date(day * DAY).getUTCDay();
    if (weekday === 0 || weekday === 6) continue;
    const open = close;
    close = Math.max(20, open + (random() - 0.5) * 3);
    const cents = (v: number) => Math.round(v * 100) / 100;
    bars.push({
      date: new Date(day * DAY).toISOString().slice(0, 10),
      open: cents(open),
      high: cents(Math.max(open, close) + random()),
      low: cents(Math.min(open, close) - random()),
      close: cents(close),
      volume: Math.round(1000 + random() * 5000) * 1000,
    });
  }
  return bars;
}

export function synthetic(symbol: string, count: number, tailCount: number): Dataset {
  const bars = walk(count, "2006-01-02");
  return { symbol, hist: bars.slice(0, -tailCount), tail: bars.slice(-tailCount), events: [] };
}

interface AdjustSample {
  bars: { date: string[]; open: number[]; high: number[]; low: number[]; close: number[] };
  events: (SymbolMeta["adjust_events"][number] & { note: string })[];
  expected: { anchors_forward: { time: string; price_raw: number; display_price: number }[] };
}

export const adjustSample = (): AdjustSample =>
  JSON.parse(readFileSync(`${REPO}contracts/fixtures/adjust/dividend_and_stock_dividend.json`, "utf-8")) as AdjustSample;

export function adjustDataset(symbol: string): Dataset {
  const { bars, events } = adjustSample();
  const tail = bars.date.map((date, i) => ({
    date,
    open: bars.open[i] as number,
    high: bars.high[i] as number,
    low: bars.low[i] as number,
    close: bars.close[i] as number,
    volume: 1_000_000,
  }));
  // 樣本的 note 是說明文字，不屬於 meta 契約欄位
  const contractEvents = events.map((event) => {
    const copy: Partial<typeof event> = { ...event };
    delete copy.note;
    return copy as SymbolMeta["adjust_events"][number];
  });
  return { symbol, hist: [], tail, events: contractEvents };
}

/** KBR1（設計文件 §6.2）。 */
function encodeKbr(bars: Bar[]): Buffer {
  const n = bars.length;
  const floats = Math.ceil((16 + 20 * n) / 8) * 8;
  const out = Buffer.alloc(floats + 16 * n);
  out.write("KBR1", 0, "ascii");
  out.writeUInt32LE(n, 4);
  out.writeUInt32LE(100, 8);
  bars.forEach((bar, i) => {
    out.writeInt32LE(toDays(bar.date), 16 + 4 * i);
    [bar.open, bar.high, bar.low, bar.close].forEach((price, column) => {
      out.writeInt32LE(Math.round(price * 100), 16 + 4 * n * (column + 1) + 4 * i);
    });
    out.writeDoubleLE(bar.volume, floats + 8 * i);
    out.writeDoubleLE(bar.volume * bar.close, floats + 8 * n + 8 * i);
  });
  return out;
}

export interface Mock {
  /** 伺服器上的線條。 */
  drawings: Map<string, DrawingSet>;
  /** 每次收到逐條操作之後，該檔的完整內容。 */
  saves: DrawingSet[];
  /** 頁面拋出的例外與 console 錯誤。 */
  pageErrors: string[];
  /** 擋住 hist 分塊直到呼叫回傳的函式。 */
  holdHist(): () => void;
}

/** 逐條寫入的最小伺服器：每條線各有版本，base 較舊即衝突（完整行為由 pytest 與 shell_sync 對真實後端驗證）。 */
function applyOps(mock: Mock, revisions: Map<string, number>, symbol: string, { ops }: DrawingOpsRequest): DrawingOpsResponse {
  const items = new Map((mock.drawings.get(symbol)?.items ?? []).map((item) => [item.id, item]));
  let rev = mock.drawings.get(symbol)?.rev ?? 0;
  const results = ops.map((op): DrawingOpResult => {
    const id = (op.item?.id ?? op.id) as string;
    const current = revisions.get(id) ?? 0;
    const existing = items.get(id);
    if (current > op.base_rev) return { op_id: op.op_id, id, status: "conflict", rev: current, ...(existing && { item: existing }) };
    revisions.set(id, ++rev);
    if (op.type === "put") items.set(id, op.item as DrawingItem);
    else items.delete(id);
    return { op_id: op.op_id, id, status: "applied", rev };
  });
  const saved: DrawingSet = { schema_version: 2, symbol, interval: "1d", rev, items: [...items.values()] };
  mock.drawings.set(symbol, saved);
  mock.saves.push(saved);
  return { symbol, rev, results };
}

export async function mockApi(page: Page, datasets: Dataset[]): Promise<Mock> {
  let histGate: Promise<void> = Promise.resolve();
  const mock: Mock = {
    drawings: new Map(),
    saves: [],
    pageErrors: [],
    holdHist() {
      let open = () => {};
      histGate = new Promise<void>((resolve) => (open = resolve));
      return open;
    },
  };
  page.on("pageerror", (error) => mock.pageErrors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") mock.pageErrors.push(message.text());
  });

  const chunks = new Map<string, { part: "hist" | "tail"; body: Buffer }>();
  const metas = new Map<string, SymbolMeta>();
  for (const { symbol, hist, tail, events, tickRule = "stock" } of datasets) {
    const parts = (["tail", "hist"] as const).flatMap((part) => {
      const bars = part === "tail" ? tail : hist;
      if (bars.length === 0) return [];
      const body = encodeKbr(bars);
      const url = `/serve/bars/daily/${symbol}.${part}.0123456789abcdef.kbr`;
      chunks.set(url, { part, body });
      const first_date = bars[0]?.date ?? null;
      const last_date = bars.at(-1)?.date ?? null;
      return [{ part, url, rows: bars.length, first_date, last_date, sha256: "0".repeat(64), bytes: body.byteLength }];
    });
    metas.set(symbol, {
      schema_version: 1,
      symbol,
      name: `測試 ${symbol}`,
      market: "TSE",
      category: "stock",
      tick_rule: tickRule,
      last_date: tail.at(-1)?.date ?? null,
      provisional_volume_date: null,
      data_version: `${tail.at(-1)?.date}+00000000`,
      chunks: parts,
      adjust_events: events,
    });
  }

  const revisions = new Map<string, number>();
  const notFound = (route: Route) => route.fulfill({ status: 404, json: { detail: "not found" } });

  await page.route("**/serve/bars/daily/*", async (route) => {
    const chunk = chunks.get(new URL(route.request().url()).pathname);
    if (!chunk) return notFound(route);
    if (chunk.part === "hist") await histGate;
    await route.fulfill({ body: chunk.body, contentType: "application/octet-stream" });
  });
  await page.route("**/api/v2/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const meta = /^\/api\/v2\/symbols\/([^/]+)\/meta$/.exec(path);
    if (meta) {
      const data = metas.get(meta[1] as string);
      return data ? route.fulfill({ json: data }) : notFound(route);
    }
    const drawings = /^\/api\/v2\/user\/drawings\/([^/]+?)(\/ops)?$/.exec(path);
    if (drawings) {
      const symbol = drawings[1] as string;
      if (drawings[2]) return route.fulfill({ json: applyOps(mock, revisions, symbol, request.postDataJSON() as DrawingOpsRequest) });
      return route.fulfill({ json: { rev: 0, ...(mock.drawings.get(symbol) ?? { schema_version: 2, symbol, interval: "1d", items: [] }) } });
    }
    // 攔截器不能串流：連上後不送事件，重連間隔拉長
    if (path === "/api/v2/user/events") return route.fulfill({ contentType: "text/event-stream", body: "retry: 600000\n\n" });
    // 預設沒開盤中行情；要測的由 live_mock.ts 蓋過去
    if (path.startsWith("/api/v2/live/")) return route.fulfill({ json: LIVE_OFF });
    return notFound(route);
  });
  return mock;
}

export async function waitForStage(page: Page, symbol: string, stage: "tail" | "complete" = "complete"): Promise<void> {
  await page.waitForFunction(
    ([s, wanted]) => window.__demo?.loaded?.symbol === s && window.__demo.loaded.stage === wanted,
    [symbol, stage] as const,
  );
}

export async function openChart(page: Page, symbol: string): Promise<void> {
  await page.goto(`/chart-demo.html?symbol=${symbol}`);
  await waitForStage(page, symbol);
  await page.waitForFunction(() => window.__demo.port.getViewport() !== null);
}

/** 圖表容器內的座標點擊（先移動，讓函式庫更新預覽）。 */
export async function clickChart(page: Page, x: number, y: number): Promise<void> {
  const box = await chartBox(page);
  await page.mouse.move(box.x + x, box.y + y);
  await page.mouse.click(box.x + x, box.y + y);
}

export async function dragChart(page: Page, from: [number, number], to: [number, number]): Promise<void> {
  const box = await chartBox(page);
  await page.mouse.move(box.x + from[0], box.y + from[1]);
  await page.mouse.down();
  await page.mouse.move(box.x + to[0], box.y + to[1], { steps: 8 });
  await page.mouse.up();
}

export async function chartBox(page: Page) {
  const box = await page.locator(".chart").boundingBox();
  if (!box) throw new Error("找不到圖表容器");
  return box;
}

export const views = (page: Page) => page.evaluate(() => window.__demo.port.getDrawingViews());
export const drawingsOf = (page: Page) => page.evaluate(() => window.__demo.port.getDrawings());
export const bars = (page: Page) => page.evaluate(() => window.__demo.port.getBars().slice());

/** 等到伺服器收到的最新內容符合條件。 */
export async function waitForSave(mock: Mock, predicate: (set: DrawingSet) => boolean): Promise<DrawingSet> {
  await expect.poll(() => mock.saves.some(predicate), { timeout: 5000 }).toBe(true);
  return mock.saves.filter(predicate).at(-1) as DrawingSet;
}

/** 以 jsonschema（repo 的 dev 依賴）驗證存檔本體，含格式檢查。 */
export function schemaErrors(body: DrawingSet): string {
  const script = [
    "import json, sys",
    "from jsonschema import Draft202012Validator, FormatChecker",
    "schema = json.load(open('contracts/drawing.schema.json'))",
    "validator = Draft202012Validator(schema, format_checker=FormatChecker())",
    "print('\\n'.join(e.json_path + ' ' + e.message for e in validator.iter_errors(json.load(sys.stdin))), end='')",
  ].join("\n");
  const run = spawnSync("uv", ["run", "python", "-c", script], {
    cwd: REPO,
    input: JSON.stringify(body),
    encoding: "utf-8",
    timeout: 30_000,
  });
  if (run.status !== 0) throw new Error(`契約驗證沒有執行成功：${run.stderr}`);
  return run.stdout;
}
