/** 日常操作的順手度：移除可復原、滑鼠與鍵盤接得上、網址記住標的、一鍵加自選、回測表單帶入。 */

import { expect, test, type Page } from "@playwright/test";

import type { Watchlist } from "../../../src/data";
import { area, drawTrendLine, drawingRows, mockShell, openShell, switchTo, waitForChart, type ShellMock } from "../shell/shell_mock";

const LIST = "11111111-1111-4111-8111-111111111111";
const seed = (mock: ShellMock) =>
  mock.watchlists.set(LIST, { id: LIST, name: "自選", symbols: ["2330", "2317", "2303"], updated_at: "2026-12-18T00:00:00.000Z" } satisfies Watchlist);
const saved = (mock: ShellMock) => mock.watchlists.get(LIST)?.symbols;
const legend = (page: Page) => page.getByLabel("最新行情");
const undo = (page: Page) => page.getByRole("status").getByRole("button", { name: "復原" });

test("移除自選與指標：通知裡可復原，Ctrl+Z 也行；之後又畫了線就先復原線條", async ({ page }) => {
  const mock = await mockShell(page);
  seed(mock);
  await openShell(page);
  await page.locator('li[data-symbol="2317"]').hover();
  await page.getByRole("button", { name: "移除 2317" }).click();
  await expect(page.getByRole("status").filter({ hasText: "已從「自選」移除 2317" })).toBeVisible();
  await expect.poll(() => saved(mock)).toEqual(["2330", "2303"]);
  await undo(page).click();
  await expect.poll(() => saved(mock)).toEqual(["2330", "2317", "2303"]);
  await expect(undo(page)).toHaveCount(0);

  const remove = async () => {
    await legend(page).getByText("SMA 20").hover();
    await legend(page).getByRole("button", { name: "移除 SMA 20" }).click();
    await expect(legend(page)).not.toContainText("SMA 20");
  };
  await remove();
  await page.keyboard.press("Control+z");
  await expect(legend(page)).toContainText("SMA 20");

  await remove();
  await drawTrendLine(page);
  await page.keyboard.press("Control+z");
  await expect(drawingRows(page)).toHaveCount(0);
  await expect(legend(page)).not.toContainText("SMA 20");
  expect(mock.pageErrors).toEqual([]);
});

test("滑鼠點過工具列後，↑↓ 與空白鍵仍切換標的", async ({ page }) => {
  seed(await mockShell(page));
  await openShell(page);
  await page.getByRole("button", { name: "週", exact: true }).click();
  await page.keyboard.press("ArrowDown");
  await waitForChart(page, "2317");
  await page.getByRole("button", { name: "前復權" }).click();
  await page.keyboard.press("Space");
  await waitForChart(page, "2303");
  await expect(area(page)).toHaveAttribute("data-interval", "1w");
  await expect(area(page)).toHaveAttribute("data-adjust", "forward");
  // 展開浮層的按鈕留著焦點：Esc 收得起來
  await page.getByRole("button", { name: "加入標的" }).click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("textbox", { name: "要加入的標的" })).toHaveCount(0);
});

test("網址與標題記住標的：上一頁、重新整理、直接開網址；逐檔翻看不塞滿上一頁", async ({ page }) => {
  const mock = await mockShell(page);
  seed(mock);
  await openShell(page);
  await expect(page).toHaveURL(/#\/\?symbol=2330$/);
  await switchTo(page, "2303", "2303");
  await expect(page).toHaveTitle(/^2303 .+ - kstock$/);
  await page.goBack();
  await waitForChart(page, "2330");
  await page.goForward();
  await waitForChart(page, "2303");

  // 別的分頁改了「上次看的標的」，重新整理仍是這一頁自己的
  await page.evaluate(() => localStorage.setItem("kstock.session", '{"symbol":"2330"}'));
  await page.reload();
  await waitForChart(page, "2303");

  await page.keyboard.press("ArrowUp");
  await waitForChart(page, "2317");
  await expect(page).toHaveURL(/symbol=2317$/);
  await page.goBack();
  await waitForChart(page, "2330");

  await page.getByRole("link", { name: "系統", exact: true }).click();
  await expect(page).toHaveTitle("系統 - kstock");
  await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).fill("2317");
  await page.keyboard.press("Enter");
  await expect(area(page)).toBeVisible();
  await waitForChart(page, "2317");
  await page.getByRole("link", { name: "系統", exact: true }).click();
  await page.getByRole("link", { name: "看盤" }).click();
  await expect(page).toHaveURL(/#\/\?symbol=2317$/);
  expect(mock.pageErrors).toEqual([]);
});

test("詳情卡的星號與指令面板：把目前標的加入、移出自選", async ({ page }) => {
  const mock = await mockShell(page);
  mock.watchlists.set(LIST, { id: LIST, name: "自選", symbols: ["2330"], updated_at: "2026-12-18T00:00:00.000Z" });
  await openShell(page);
  await switchTo(page, "2317", "2317");
  const detail = page.getByRole("region", { name: "標的詳情" });
  await detail.getByRole("button", { name: "加入自選" }).click();
  await expect.poll(() => saved(mock)).toEqual(["2330", "2317"]);
  await detail.getByRole("button", { name: "移出自選" }).click();
  await expect.poll(() => saved(mock)).toEqual(["2330"]);
  await page.keyboard.press("Control+k");
  await page.keyboard.type("自選");
  await expect(page.getByRole("dialog", { name: "指令面板" }).getByRole("option").first()).toHaveText("把 2317 加入自選");
  await page.keyboard.press("Enter");
  await expect.poll(() => saved(mock)).toEqual(["2330", "2317"]);
});
