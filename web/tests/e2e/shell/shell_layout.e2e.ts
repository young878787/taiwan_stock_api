/** 版面（計畫書 P1）：圖例、圖型、座標、顯示區間、截圖、字型下載量，以及三種寬度。 */
import { expect, test } from "@playwright/test";

import { area, mockShell, openShell } from "./shell_mock";

const FONT_LIMIT_BYTES = 800_000;

test("圖例：顯示最後一根與指標值，可隱藏、移除", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const legend = page.getByLabel("最新行情");
  await expect(page.getByTestId("legend-date")).toHaveText("2008-04-18");
  await expect(page.getByTestId("change")).toHaveText(/^[+−-]?[\d.,]+ \([+−-]?\d+\.\d{2}%\)$/);
  await expect(legend).toContainText(/SMA 20\s*[\d.,]+/);

  // 十字線移到前面的 K 棒，圖例跟著換日期，移開後回到最後一根
  const box = await page.locator(".chart-area .chart").boundingBox();
  if (!box) throw new Error("找不到圖表容器");
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.5);
  await expect(page.getByTestId("legend-date")).not.toHaveText("2008-04-18");
  await page.mouse.move(box.x + box.width / 2, box.y - 30);
  await expect(page.getByTestId("legend-date")).toHaveText("2008-04-18");

  await legend.getByText("SMA 20").hover();
  await legend.getByRole("button", { name: "隱藏 SMA 20" }).click();
  await expect.poll(() => [...mock.layouts.values()][0]?.indicators.find((i) => i.id === "sma")?.visible).toBe(false);
  await legend.getByRole("button", { name: "移除 SMA 20" }).click();
  await expect.poll(() => [...mock.layouts.values()][0]?.indicators.map((i) => i.id)).toEqual(["vol_ma"]);
  expect(mock.pageErrors).toEqual([]);
});

test("圖型與價格座標存進版面，重整後還原", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await page.getByRole("button", { name: "圖型" }).click();
  await page.getByRole("menuitemradio", { name: /空心 K 棒/ }).click();
  await page.getByRole("button", { name: "對數" }).click();
  await expect.poll(() => [...mock.layouts.values()][0]).toMatchObject({ chart_type: "hollow", price_scale: "log" });
  await page.reload();
  await expect(area(page)).toHaveAttribute("data-status", "ready");
  await expect(area(page)).toHaveAttribute("data-scale", "log");
  await page.getByRole("button", { name: "圖型" }).click();
  await expect(page.getByRole("menuitemradio", { name: /空心 K 棒/ })).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menuitemradio")).toHaveCount(0);
  expect(mock.pageErrors).toEqual([]);
});

test("顯示區間：短區間用日 K，5 年用週 K，全部用月 K", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  for (const [name, interval] of [["5年", "1w"], ["全部", "1mo"], ["3月", "1d"]] as const) {
    await page.getByRole("group", { name: "顯示區間" }).getByRole("button", { name }).click();
    await expect(area(page)).toHaveAttribute("data-interval", interval);
  }
  expect(mock.pageErrors).toEqual([]);
});

test("截圖：下載 PNG，檔名帶代碼、週期與資料日期", async ({ page }) => {
  await mockShell(page);
  await openShell(page);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "匯出" }).click();
  await page.getByRole("menuitem", { name: "下載圖片" }).click();
  expect((await download).suggestedFilename()).toBe("2330_1d_2008-04-18.png");
});

test("右側直軌：再點一次收合，圖表變寬", async ({ page }) => {
  await mockShell(page);
  await openShell(page);
  const width = async () => (await page.locator(".chart-area .chart canvas").first().boundingBox())?.width ?? 0;
  const before = await width();
  await page.getByRole("tab", { name: "自選" }).click();
  await expect(page.getByRole("tabpanel")).toHaveCount(0);
  await expect.poll(width).toBeGreaterThan(before + 200);
});

for (const width of [1920, 1280, 390]) {
  test(`${width}px：不水平捲動、按鈕不超出畫面、首屏字型 ≤ 800 KB`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await mockShell(page);
    await openShell(page);
    await page.waitForLoadState("networkidle");
    await page.waitForFunction(() => document.fonts.status === "loaded");
    const bytes = await page.evaluate(() =>
      (performance.getEntriesByType("resource") as PerformanceResourceTiming[])
        .filter((entry) => entry.name.includes(".woff2"))
        .reduce((sum, entry) => sum + entry.encodedBodySize, 0),
    );
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    const clipped = await page.locator(".topbar button:visible, .topbar a:visible").evaluateAll((nodes) =>
      nodes.filter((n) => n.getBoundingClientRect().right > window.innerWidth).map((n) => n.textContent),
    );
    expect(clipped).toEqual([]);
    process.stdout.write(`  [size] ${width}px 首屏字型 ${(bytes / 1000).toFixed(0)} KB\n`);
    expect(bytes).toBeGreaterThan(0);
    expect(bytes).toBeLessThanOrEqual(FONT_LIMIT_BYTES);
    await expect(page.getByRole("toolbar", { name: "繪圖工具" })).toBeVisible({ visible: width > 760 });
  });
}
