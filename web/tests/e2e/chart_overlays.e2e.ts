/** 24 種繪圖工具與共通操作：畫、存、重整還原、拖動、樣式、磁吸、複製、圖層、右鍵、雙擊。 */
import { expect, test, type Page } from "@playwright/test";

import type { DrawingTool } from "../../src/chart";
import type { DrawingItem } from "../../src/data";
import {
  bars,
  chartBox,
  clickChart,
  dragChart,
  drawingsOf,
  mockApi,
  openChart,
  schemaErrors,
  synthetic,
  views,
  waitForSave,
  waitForStage,
  type Dataset,
} from "./chart_mock";

type At = [number, number];

const DEMO = { extendLeft: false, middleLine: true };
/** 點擊的位置；手繪為按著經過的位置。 */
const TOOLS: Record<DrawingTool, At[]> = {
  trend_line: [[300, 200], [500, 300]],
  ray: [[300, 200], [500, 300]],
  horizontal_line: [[500, 300]],
  horizontal_ray: [[500, 300]],
  vertical_line: [[500, 300]],
  cross_line: [[500, 300]],
  arrow: [[300, 200], [500, 300]],
  parallel_channel: [[300, 300], [500, 200], [400, 350]],
  rectangle: [[300, 200], [500, 300]],
  ellipse: [[300, 200], [500, 300]],
  triangle: [[300, 200], [500, 300], [350, 380]],
  polyline: [[300, 200], [400, 300], [500, 220], [600, 320]],
  brush: [[300, 200], [340, 260], [420, 220], [500, 300]],
  highlighter: [[300, 200], [340, 260], [420, 220], [500, 300]],
  fib_retracement: [[300, 200], [500, 300]],
  fib_extension: [[300, 300], [400, 200], [500, 260]],
  fib_channel: [[300, 300], [500, 200], [400, 350]],
  long_position: [[500, 250]],
  short_position: [[500, 250]],
  text: [[500, 250]],
  callout: [[500, 300], [600, 200]],
  price_label: [[500, 250]],
  measure: [[300, 300], [500, 200]],
  limit_price: [[500, 250]],
};
const ALL = Object.keys(TOOLS) as DrawingTool[];

const start = (page: Page, tool: DrawingTool) =>
  page.evaluate(([name, options]) => window.__demo.port.startDrawing(name, { ...options, ...(name === "callout" || name === "text" ? { text: "第一行\n第二行" } : {}) }), [tool, DEMO] as const);

async function draw(page: Page, tool: DrawingTool, points = TOOLS[tool]): Promise<void> {
  await start(page, tool);
  if (tool === "brush" || tool === "highlighter") {
    const box = await chartBox(page);
    const [first, ...rest] = points as [At, ...At[]];
    await page.mouse.move(box.x + first[0], box.y + first[1]);
    await page.mouse.down();
    for (const [x, y] of rest) await page.mouse.move(box.x + x, box.y + y, { steps: 10 });
    await page.mouse.up();
  } else {
    for (const [x, y] of points) await clickChart(page, x, y);
    if (tool === "polyline") await page.keyboard.press("Enter");
  }
  expect(await page.evaluate(() => window.__demo.port.activeTool()), `${tool} 應已完成`).toBeNull();
}

/** 目前唯一一條線的第一個錨點（圖表座標）。 */
async function firstAnchor(page: Page): Promise<At> {
  const anchor = (await views(page))[0]?.anchors[0];
  return [anchor?.x ?? NaN, anchor?.y ?? NaN];
}
const only = async (page: Page): Promise<DrawingItem> => (await drawingsOf(page))?.items[0] as DrawingItem;
const errorsOf = (page: Page) => page.evaluate(() => window.__demo.errors);

/** 600 根，中段有一次除息。 */
function withDividend(): Dataset {
  const data = synthetic("2330", 600, 250);
  const at = data.tail[190];
  const before = data.tail[189];
  if (!at || !before) throw new Error("樣本太短");
  return { ...data, events: [{ ex_date: at.date, prev_close: before.close, ref_price: before.close - 3, kind: "cash_dividend" }] };
}

for (const tool of ALL) {
  test(`${tool}：畫 → 存 → 重整還在 → 拖動 → 改樣式`, async ({ page }) => {
    const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
    await openChart(page, "2330");
    await draw(page, tool);
    const [drawn] = (await waitForSave(mock, (s) => s.items.length === 1)).items as [DrawingItem];
    expect(drawn.tool).toBe(tool);
    const before = await firstAnchor(page);

    await page.reload();
    await waitForStage(page, "2330");
    await expect.poll(async () => (await views(page)).length).toBe(1);
    expect(await only(page)).toEqual(drawn);
    const after = await firstAnchor(page);
    expect(Math.hypot(after[0] - before[0], after[1] - before[1])).toBeLessThan(1);

    // 拖動：未選取時按住錨點即可；漲跌停價只看日期，往旁邊拖
    await dragChart(page, after, [after[0] + 40, after[1] + 30]);
    const moved = await waitForSave(mock, (s) => s.items[0]?.updated_at !== undefined);
    expect(moved.items[0]?.points).not.toEqual(drawn.points);
    expect(moved.items[0]?.points).toHaveLength(drawn.points.length);
    expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).toBe(drawn.id);

    await page.evaluate((id) => {
      window.__demo.port.updateDrawing(id, { style: { color: "#9c27b0", width: 4, dash: "dashed", fill: "#9c27b033", font_size: 18 } });
    }, drawn.id);
    const styled = await waitForSave(mock, (s) => s.items[0]?.style?.width === 4);
    expect(styled.items[0]?.points).toEqual(moved.items[0]?.points);
    expect(await errorsOf(page)).toEqual([]);
    expect(mock.pageErrors).toEqual([]);
  });
}

test("全部工具：符合契約；切換復權、週期、座標軸再切回，正本一個字都不變", async ({ page }) => {
  const mock = await mockApi(page, [withDividend()]);
  await openChart(page, "2330");
  for (const tool of ALL) await draw(page, tool);
  const saved = await waitForSave(mock, (s) => s.items.length === ALL.length);
  expect(schemaErrors(saved)).toBe("");
  const before = await drawingsOf(page);
  const placed = await views(page);
  const count = mock.saves.length;

  await page.evaluate(() => {
    const { port } = window.__demo;
    for (const scale of ["log", "percent", "linear"] as const) {
      port.setPriceScale(scale);
      for (const adjust of ["forward", "none"] as const) {
        port.setAdjust(adjust);
        for (const interval of ["1w", "1mo", "1d"] as const) port.setInterval(interval);
      }
    }
  });
  await page.waitForTimeout(400);
  expect(await drawingsOf(page)).toEqual(before);
  expect(mock.saves).toHaveLength(count);
  // 同一根、同一價
  expect((await views(page)).map((v) => v.anchors.map((a) => [a.barIndex, a.displayPrice]))).toEqual(
    placed.map((v) => v.anchors.map((a) => [a.barIndex, a.displayPrice])),
  );
  expect(await errorsOf(page)).toEqual([]);
  expect(mock.pageErrors).toEqual([]);
});

test("對數軸：錨點落在點擊處，拖動存成該處的價格", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  await page.getByLabel("座標軸").selectOption("log");
  await draw(page, "trend_line");
  const [a, b] = (await views(page))[0]?.anchors ?? [];
  expect(Math.abs((a?.y ?? 0) - 200)).toBeLessThan(1.5);
  expect(Math.abs((b?.y ?? 0) - 300)).toBeLessThan(1.5);
  await dragChart(page, [a?.x ?? 0, a?.y ?? 0], [300, 120]);
  await waitForSave(mock, (s) => s.items[0]?.updated_at !== undefined);
  expect(Math.abs(((await views(page))[0]?.anchors[0]?.y ?? 0) - 120)).toBeLessThan(1.5);
  // 三個像素位置的價格在對數軸上等比：log(p) 與 y 成線性
  const points = await page.evaluate(() => window.__demo.port.getDrawingViews()[0]?.anchors.map((x) => [x.y, x.displayPrice] as const));
  await draw(page, "horizontal_line", [[700, 210]]);
  const line = (await views(page))[1]?.anchors[0];
  const [[y1, p1], [y2, p2]] = points as [[number, number], [number, number]];
  const expected = Math.exp(Math.log(p1) + ((Math.log(p2) - Math.log(p1)) * ((line?.y ?? 0) - y1)) / (y2 - y1));
  expect(Math.abs((line?.displayPrice ?? 0) / expected - 1)).toBeLessThan(0.002);
});

test("兩點工具按住拖到終點放開即成立；Shift 吸附水平與 45 度；連續繪圖", async ({ page }) => {
  await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  await start(page, "trend_line");
  await dragChart(page, [300, 200], [500, 300]);
  expect(await page.evaluate(() => window.__demo.port.activeTool())).toBeNull();
  expect((await only(page)).points).toHaveLength(2);

  await start(page, "trend_line");
  await clickChart(page, 300, 350);
  await page.keyboard.down("Shift");
  await clickChart(page, 500, 365);
  await page.keyboard.up("Shift");
  const flat = (await drawingsOf(page))?.items[1]?.points ?? [];
  expect(flat[0]?.price_raw).toBe(flat[1]?.price_raw);

  await page.evaluate(() => window.__demo.port.setContinuousDrawing(true));
  await start(page, "horizontal_line");
  await clickChart(page, 600, 100);
  await clickChart(page, 600, 140);
  expect(await page.evaluate(() => window.__demo.port.activeTool())).toBe("horizontal_line");
  await page.evaluate(() => window.__demo.port.cancelDrawing());
  expect(await views(page)).toHaveLength(4);
});

test("磁吸：畫線與拖把手都吸到開高低收；按住 Ctrl 暫時反轉", async ({ page }) => {
  await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  const series = await bars(page);
  const ohlc = async (index: number, anchor = 0) => {
    const view = (await views(page))[index]?.anchors[anchor];
    const bar = series[view?.barIndex ?? -1];
    return { price: view?.priceRaw, on: [bar?.open, bar?.high, bar?.low, bar?.close].includes(view?.priceRaw) };
  };
  await page.getByLabel("磁吸").selectOption("strong");
  await draw(page, "trend_line", [[300, 260], [500, 330]]);
  expect((await ohlc(0)).on).toBe(true);
  expect((await ohlc(0, 1)).on).toBe(true);
  const handle = await firstAnchor(page);
  await dragChart(page, handle, [360, 100]);
  expect((await ohlc(0)).on).toBe(true);

  await page.keyboard.down("Control");
  await draw(page, "horizontal_line", [[700, 90]]);
  await page.keyboard.up("Control");
  const free = (await views(page))[1]?.anchors[0];
  expect(Math.abs((free?.y ?? 0) - 90)).toBeLessThan(1.5);
  expect((await ohlc(1)).on).toBe(false);
});

test("複製錯開約 20px、圖層順序跨裝置一致、全部鎖定與隱藏", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  await draw(page, "rectangle");
  const source = await only(page);
  const copy = await page.evaluate((item) => window.__demo.port.insertCopy(item), source);
  expect(copy).not.toBeNull();
  const [first, second] = await views(page);
  const shift = [0, 1].map((i) => [
    (second?.anchors[i]?.x ?? 0) - (first?.anchors[i]?.x ?? 0),
    (second?.anchors[i]?.y ?? 0) - (first?.anchors[i]?.y ?? 0),
  ]);
  for (const [dx, dy] of shift as At[]) {
    expect(dx).toBeGreaterThan(9);
    expect(dx).toBeLessThan(31);
    expect(Math.abs(dy - 20)).toBeLessThan(1.5);
  }
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).toBe(copy);

  // 重疊處點到的是上層那條
  const [x, y]: At = [450, 290];
  await clickChart(page, x, y);
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).toBe(copy);
  await page.evaluate((id) => window.__demo.port.reorderDrawing(id, "front"), source.id);
  await clickChart(page, 900, 60);
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).toBeNull();
  await clickChart(page, x, y);
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).toBe(source.id);
  const saved = await waitForSave(mock, (s) => s.items.some((i) => i.id === source.id && i.z !== undefined));
  expect(schemaErrors(saved)).toBe("");

  await page.evaluate(() => window.__demo.port.setDrawingsLocked(true));
  const locked = await drawingsOf(page);
  await dragChart(page, [450, 290], [500, 350]);
  expect(await drawingsOf(page)).toEqual(locked);
  await page.evaluate(() => {
    window.__demo.port.setDrawingsLocked(false);
    window.__demo.port.setDrawingsHidden(true);
  });
  // 上一步在鎖定時拖動等於平移圖表：線條跟著移動了 50px
  const at: At = [(await firstAnchor(page))[0] + 100, (await firstAnchor(page))[1] + 60];
  await clickChart(page, ...at);
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing()), "隱藏的線點不到").toBeNull();
  expect(await drawingsOf(page)).toEqual(locked);
  await page.evaluate(() => window.__demo.port.setDrawingsHidden(false));
  await clickChart(page, ...at);
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).not.toBeNull();
});

test("右鍵回報線條與位置且不刪除；雙擊開啟設定；命中範圍 ±6px", async ({ page }) => {
  await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  await draw(page, "horizontal_line");
  const { id } = await only(page);
  const [, y] = await firstAnchor(page);
  const box = await chartBox(page);
  await page.mouse.click(box.x + 200, box.y + y + 5, { button: "right" });
  await page.mouse.click(box.x + 200, box.y + y + 60, { button: "right" });
  const menus = await page.evaluate(() => window.__demo.menus);
  expect(menus.map((m) => m.drawingId)).toEqual([id, null]);
  const series = await bars(page);
  expect(series.map((b) => b.date)).toContain(menus[1]?.date);
  expect(menus[1]?.priceRaw).toBeLessThan((await only(page)).points[0]?.price_raw ?? 0);
  expect(menus[1]).toMatchObject({ x: box.x + 200 });
  expect(await views(page)).toHaveLength(1);

  // 剛畫完的一小段時間內，雙擊視為放錨點的連點
  await page.waitForTimeout(450);
  await page.mouse.dblclick(box.x + 250, box.y + y - 5);
  expect(await page.evaluate(() => window.__demo.activated)).toEqual([id]);

  // 游標變化；空白處平移圖表，不影響線條
  const cursor = () => page.evaluate(() => {
    const canvas = [...document.querySelectorAll<HTMLElement>(".chart *")].find((el) => el.style.cursor === "pointer");
    return canvas !== undefined;
  });
  await page.mouse.move(box.x + 300, box.y + y + 6);
  await expect.poll(cursor).toBe(true);
  await page.mouse.move(box.x + 300, box.y + y + 40);
  await expect.poll(cursor).toBe(false);
  const before = await drawingsOf(page);
  const left = (await page.evaluate(() => window.__demo.port.getViewport()))?.lastBarX ?? 0;
  await dragChart(page, [600, y + 60], [500, y + 60]);
  const right = (await page.evaluate(() => window.__demo.port.getViewport()))?.lastBarX ?? 0;
  expect(left - right).toBeGreaterThan(80);
  expect(await drawingsOf(page)).toEqual(before);
});

test("多空單：四個把手獨立、拖身體平移、前復權下風報比不變", async ({ page }) => {
  const mock = await mockApi(page, [withDividend()]);
  await openChart(page, "2330");
  await draw(page, "long_position", [[500, 250]]);
  const placed = async () => (await views(page))[0]?.anchors ?? [];
  const start = await only(page);
  const [entry, target, stop] = await placed();
  const width = (target?.x ?? 0) - (entry?.x ?? 0);
  const viewport = (await chartBox(page)).width;
  expect(width).toBeGreaterThan(viewport / 7);
  expect(width).toBeLessThan(viewport / 4);
  expect(target?.y).toBeLessThan(entry?.y ?? 0);
  expect(stop?.y).toBeGreaterThan(entry?.y ?? 0);

  // 停利把手在左緣；拖過進場價只會停在差一檔處
  await dragChart(page, [entry?.x ?? 0, target?.y ?? 0], [entry?.x ?? 0, (target?.y ?? 0) - 30]);
  const raised = await only(page);
  expect(raised.points[1]?.price_raw).toBeGreaterThan(start.points[1]?.price_raw ?? 0);
  expect([raised.points[0], raised.points[2]]).toEqual([start.points[0], start.points[2]]);
  await dragChart(page, [entry?.x ?? 0, stop?.y ?? 0], [entry?.x ?? 0, 80]);
  const crossed = await only(page);
  expect(crossed.points[2]?.price_raw).toBeLessThan(crossed.points[0]?.price_raw ?? 0);
  expect(crossed.points[1]).toEqual(raised.points[1]);

  await dragChart(page, [target?.x ?? 0, entry?.y ?? 0], [(target?.x ?? 0) - 60, entry?.y ?? 0]);
  const narrow = await only(page);
  expect((narrow.points[1]?.time ?? "") < (crossed.points[1]?.time ?? "")).toBe(true);
  expect(narrow.points[1]?.time).toBe(narrow.points[2]?.time);
  expect(narrow.points[0]).toEqual(crossed.points[0]);

  const ratio = () => page.evaluate((id) => window.__demo.port.getPositionSummary(id)?.riskReward, start.id);
  const before = await ratio();
  const saved = await waitForSave(mock, (s) => s.items[0]?.points[1]?.time === narrow.points[1]?.time);
  expect(schemaErrors(saved)).toBe("");
  await page.getByLabel("復權").selectOption("forward");
  expect(await ratio()).toBe(before);
  expect(await only(page)).toEqual(narrow);
});

test("折線雙擊結束；取消不留線；漲跌停價只支援股票檔位", async ({ page }) => {
  await mockApi(page, [synthetic("2330", 600, 250), { ...synthetic("0050", 600, 250), tickRule: "etf" }]);
  await openChart(page, "2330");
  await start(page, "polyline");
  await clickChart(page, 300, 200);
  await clickChart(page, 400, 300);
  const box = await chartBox(page);
  await page.mouse.dblclick(box.x + 500, box.y + 220);
  expect((await only(page)).points).toHaveLength(3);
  // 剛畫完的雙擊不算開啟設定
  expect(await page.evaluate(() => window.__demo.activated)).toEqual([]);
  await start(page, "triangle");
  await clickChart(page, 300, 400);
  await page.evaluate(() => window.__demo.port.cancelDrawing());
  expect(await views(page)).toHaveLength(1);
  expect(await errorsOf(page)).toEqual([]);

  await openChart(page, "0050");
  await start(page, "limit_price");
  expect(await page.evaluate(() => window.__demo.port.activeTool())).toBeNull();
  expect((await errorsOf(page)).map((e) => e.code)).toEqual(["drawing"]);
});

test("全部工具的畫面：淺色與深色截圖", async ({ page }) => {
  const mock = await mockApi(page, [withDividend()]);
  await page.setViewportSize({ width: 1800, height: 1100 });
  await openChart(page, "2330");
  // 每種工具一格，6 欄 × 4 列；由 TOOLS 的座標縮放進格子
  const [columns, cell] = [6, { x: 275, y: 200 }];
  for (const [i, tool] of ALL.entries()) {
    const origin: At = [20 + (i % columns) * cell.x, 110 + Math.floor(i / columns) * cell.y];
    await draw(page, tool, TOOLS[tool].map(([x, y]): At => [origin[0] + (x - 280) * 0.65, origin[1] + (y - 190) * 0.75]));
  }
  await page.evaluate(() => window.__demo.port.setIndicators([]));
  await page.screenshot({ path: "test-results/overlays-light.png" });
  await page.evaluate(() => window.__demo.port.setTheme("dark"));
  await page.waitForTimeout(100);
  await page.screenshot({ path: "test-results/overlays-dark.png" });
  expect(await views(page)).toHaveLength(ALL.length);
  expect(await errorsOf(page)).toEqual([]);
  expect(mock.pageErrors).toEqual([]);
});
