/** 畫線存檔還原、復權換算、週圖拖動、分段載入與切換標的。 */
import { expect, test } from "@playwright/test";

import type { DrawingSet } from "../../src/data";
import {
  adjustDataset,
  adjustSample,
  bars,
  chartBox,
  clickChart,
  dragChart,
  drawingsOf,
  mockApi,
  openChart,
  synthetic,
  views,
  waitForSave,
  waitForStage,
} from "./chart_mock";

const stored = (symbol: string, items: DrawingSet["items"]): DrawingSet => ({ schema_version: 2, symbol, interval: "1d", items });

/** 日期不得隨瀏覽器時區差一天：兩個時區各跑一次。 */
for (const timezoneId of ["Asia/Taipei", "America/New_York"]) {
  test.describe(`時區 ${timezoneId}`, () => {
    test.use({ timezoneId });

    test("畫趨勢線 → 重整 → 原樣還原", async ({ page }) => {
      const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
      await openChart(page, "2330");

      await page.getByRole("button", { name: "趨勢線" }).click();
      await clickChart(page, 600, 150);
      await clickChart(page, 900, 250);
      const saved = await waitForSave(mock, (s) => s.items.length === 1);
      const [item] = saved.items;
      expect(item).toMatchObject({ tool: "trend_line", created_mode: "raw" });

      // 錨點日期＝點到的那根 K 棒的日期；價格＝畫面上的價格
      const before = (await views(page))[0];
      const series = await bars(page);
      before?.anchors.forEach((anchor) => {
        expect(series[anchor.barIndex]?.date).toBe(anchor.time);
        expect(anchor.displayPrice).toBeCloseTo(anchor.priceRaw, 3);
      });
      expect(Math.abs((before?.anchors[0]?.x ?? 0) - 600)).toBeLessThan(8);
      expect(Math.abs((before?.anchors[0]?.y ?? 0) - 150)).toBeLessThan(3);

      await page.reload();
      await waitForStage(page, "2330");
      await expect.poll(async () => (await views(page)).length).toBe(1);
      expect((await drawingsOf(page))?.items).toEqual(saved.items);
      const after = (await views(page))[0];
      after?.anchors.forEach((anchor, i) => {
        const original = before?.anchors[i];
        expect(anchor.time).toBe(original?.time);
        expect(anchor.priceRaw).toBe(original?.priceRaw);
        expect(anchor.x).toBeCloseTo(original?.x ?? NaN, 0);
        expect(anchor.y).toBeCloseTo(original?.y ?? NaN, 0);
      });
      expect(mock.saves).toHaveLength(1);
      expect(mock.pageErrors).toEqual([]);
    });
  });
}

test("切前復權後錨點顯示價等於樣本 anchors_forward；拖動後存回原始價", async ({ page }) => {
  const anchors = adjustSample().expected.anchors_forward;
  const mock = await mockApi(page, [adjustDataset("1101")]);
  mock.drawings.set(
    "1101",
    stored(
      "1101",
      anchors.map((a, i) => ({
        id: `00000000-0000-4000-8000-00000000000${i}`,
        tool: "horizontal_line",
        points: [{ time: a.time, price_raw: a.price_raw }],
        created_mode: "raw",
        created_at: "2026-12-22T00:00:00Z",
      })),
    ),
  );
  await openChart(page, "1101");
  await expect.poll(async () => (await views(page)).length).toBe(anchors.length);
  for (const [i, view] of (await views(page)).entries()) expect(view.anchors[0]?.displayPrice).toBe(anchors[i]?.price_raw);

  await page.getByLabel("復權").selectOption("forward");
  const adjusted = await views(page);
  adjusted.forEach((view, i) => {
    const [anchor] = view.anchors;
    expect(anchor?.time).toBe(anchors[i]?.time);
    expect(anchor?.priceRaw).toBe(anchors[i]?.price_raw);
    expect(Math.abs((anchor?.displayPrice ?? NaN) - (anchors[i]?.display_price ?? NaN))).toBeLessThanOrEqual(1e-9 * 100);
  });
  // 只看不改：切換檢視不得寫回伺服器
  await page.waitForTimeout(400);
  expect(mock.saves).toHaveLength(0);

  // 只往下拖第一條（2026-06-01）：日期不變，價格除以該日因子換回原始價
  const first = adjusted[0]?.anchors[0];
  const y = first?.y ?? 0;
  await dragChart(page, [300, y], [300, y + 40]);
  const saved = await waitForSave(mock, (s) => s.items.length === anchors.length);
  const moved = (await views(page))[0]?.anchors[0];
  expect(saved.items[0]?.points[0]?.time).toBe("2026-06-01");
  expect(moved?.displayPrice ?? NaN).toBeLessThan(first?.displayPrice ?? NaN);
  const factor = (anchors[0]?.display_price ?? NaN) / (anchors[0]?.price_raw ?? NaN);
  expect(saved.items[0]?.points[0]?.price_raw).toBeCloseTo((moved?.displayPrice ?? NaN) / factor, 3);
  expect(saved.items.slice(1).map((i) => i.points[0]?.price_raw)).toEqual(anchors.slice(1).map((a) => a.price_raw));

  await page.getByLabel("復權").selectOption("none");
  expect((await views(page))[0]?.anchors[0]?.displayPrice).toBe(saved.items[0]?.points[0]?.price_raw);
  expect(mock.pageErrors).toEqual([]);
});

test("週圖：停牌日與未來的錨點都畫得出；拖動後存該桶日期", async ({ page }) => {
  const mock = await mockApi(page, [adjustDataset("1101")]);
  const item = (n: number, time: string, price: number): DrawingSet["items"][number] => ({
    id: `00000000-0000-4000-8000-00000000000${n}`,
    tool: "horizontal_line",
    points: [{ time, price_raw: price }],
    created_mode: "raw",
    created_at: "2026-12-22T00:00:00Z",
  });
  // 06-02 是週二；06-09 停牌；07-01 在最後一根之後
  mock.drawings.set("1101", stored("1101", [item(1, "2026-06-02", 101), item(2, "2026-06-09", 95), item(3, "2026-07-01", 89)]));
  await openChart(page, "1101");
  await page.getByLabel("週期").selectOption("1w");
  expect((await bars(page)).map((b) => b.date)).toEqual(["2026-06-05", "2026-06-12", "2026-06-15"]);
  const weekly = await views(page);
  expect(weekly.map((v) => v.anchors[0]?.barIndex)).toEqual([0, 1, 4]);
  expect(weekly.map((v) => v.anchors[0]?.time)).toEqual(["2026-06-02", "2026-06-09", "2026-07-01"]);

  const y = weekly[0]?.anchors[0]?.y ?? 0;
  await dragChart(page, [300, y], [300, y - 30]);
  const saved = await waitForSave(mock, (s) => s.items[0]?.points[0]?.price_raw !== 101);
  expect(saved.items[0]?.points[0]?.time).toBe("2026-06-05");
  expect(saved.items[0]?.points[0]?.price_raw).toBeGreaterThan(101);
  expect(saved.items.slice(1)).toEqual([item(2, "2026-06-09", 95), item(3, "2026-07-01", 89)]);
  expect(mock.pageErrors).toEqual([]);
});

test("tail 先畫、hist 後補不跳動視窗", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
  const release = mock.holdHist();
  await page.goto("/chart-demo.html?symbol=2330");
  await waitForStage(page, "2330", "tail");
  await page.waitForFunction(() => window.__demo.port.getViewport() !== null);
  expect(await bars(page)).toHaveLength(250);

  // 先捲動、縮放，確認補資料後停在原處
  await dragChart(page, [400, 200], [700, 200]);
  const box = await chartBox(page);
  await page.mouse.move(box.x + 500, box.y + 200);
  await page.mouse.wheel(0, -200);
  // 價格軸變窄會延後一段時間才生效（函式庫防抖動）；等它定下來再量，比的才是視窗位置
  await page.waitForTimeout(500);
  await page.evaluate(() => window.__demo.port.resize());
  await page.waitForTimeout(100);
  const before = await page.evaluate(() => window.__demo.port.getViewport());

  release();
  await waitForStage(page, "2330", "complete");
  expect(await bars(page)).toHaveLength(600);
  const after = await page.evaluate(() => window.__demo.port.getViewport());
  expect(after?.barWidth).toBeCloseTo(before?.barWidth ?? NaN, 6);
  expect(after?.to).toBe(before?.to);
  expect(after?.from).toBe(before?.from);
  expect(mock.pageErrors).toEqual([]);
});

test("切換標的：舊標的的線條先存檔，各看各的", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 300, 250), synthetic("2454", 260, 250)]);
  await openChart(page, "2330");
  await page.getByRole("button", { name: "水平線" }).click();
  await clickChart(page, 600, 200);

  const input = page.getByLabel("代碼");
  await input.fill("2454");
  await input.press("Enter");
  await waitForStage(page, "2454");
  await waitForSave(mock, (s) => s.symbol === "2330" && s.items.length === 1);
  expect(await views(page)).toHaveLength(0);

  await input.fill("2330");
  await input.press("Enter");
  await waitForStage(page, "2330");
  await expect.poll(async () => (await views(page)).length).toBe(1);
  expect(mock.saves.every((s) => s.symbol === "2330")).toBe(true);
  expect(mock.pageErrors).toEqual([]);
});
