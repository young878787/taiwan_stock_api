/**
 * 線條同步（計畫書 P0）：對真實後端（本機、全新資料庫）驗證逐條寫入、即時通知、離線補送與衝突。
 * 每個測試用不同代碼，互不干擾。
 */
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

import { PORT, REAL_HEADER } from "../vite.config";
import { synthetic } from "../chart_mock";
import { area, drawingMain, drawingRows, drawTrendLine, mockShell, pickDash, styleBar, switchTo, openTab, signIn, useRealDrawings, type ShellMock } from "../shell/shell_mock";

async function device(browser: Browser, symbol: string, context?: BrowserContext, username?: string): Promise<{ page: Page; mock: ShellMock; context: BrowserContext }> {
  const owner = context ?? (await browser.newContext({ baseURL: `http://127.0.0.1:${PORT}`, viewport: { width: 1280, height: 720 } }));
  const user = await signIn(owner, username);
  const page = await owner.newPage();
  const mock = await mockShell(page, [...new Set(["2330", symbol])].map((s) => synthetic(s, 600, 250)), { user });
  await useRealDrawings(page);
  await page.route(/\/(api\/v2|serve)\//, (route) => (mock.offline ? route.abort("connectionrefused") : route.fallback()));
  await page.goto("/"); // 同一瀏覽器的第二個分頁會接續上次的標的
  await expect(area(page)).toHaveAttribute("data-status", "ready");
  await switchTo(page, symbol, symbol);
  await openTab(page, "物件");
  return { page, mock, context: owner };
}

const sync = (page: Page) => page.getByTestId("sync-status");
const serverItems = async (page: Page, symbol: string) => {
  const response = await page.request.get(`/api/v2/user/drawings/${symbol}`, { headers: { [REAL_HEADER]: "1" } });
  return ((await response.json()) as { items: { id: string; style?: { color?: string } }[] }).items;
};

test("兩台裝置：一邊畫、改、刪，另一邊 1 秒內跟著變", async ({ browser }) => {
  const a = await device(browser, "2317");
  const b = await device(browser, "2317");
  await drawTrendLine(a.page);
  await expect(drawingRows(b.page)).toHaveCount(1, { timeout: 1000 });
  await expect(sync(a.page)).toHaveText("線條已儲存");

  await drawingMain(b.page).click();
  await styleBar(b.page).getByRole("button", { name: "鎖定" }).click();
  await drawingMain(a.page).click();
  await expect(styleBar(a.page).getByRole("button", { name: "鎖定" })).toHaveAttribute("aria-pressed", "true", { timeout: 1000 });

  await a.page.keyboard.press("Delete");
  await expect(drawingRows(b.page)).toHaveCount(0, { timeout: 1000 });
  await a.page.keyboard.press("Control+z");
  await expect(drawingRows(b.page)).toHaveCount(1, { timeout: 1000 });
  expect([...a.mock.pageErrors, ...b.mock.pageErrors]).toEqual([]);
  await a.context.close();
  await b.context.close();
});

test("同一瀏覽器兩個分頁：只有一條通知連線，兩頁都收得到", async ({ browser }) => {
  const a = await device(browser, "2303");
  const connections: string[] = [];
  a.context.on("request", (request) => {
    if (request.url().endsWith("/events")) connections.push(request.url());
  });
  const b = await device(browser, "2303", a.context);
  await drawTrendLine(b.page);
  await expect(drawingRows(a.page)).toHaveCount(1, { timeout: 1000 });
  await drawTrendLine(a.page, 0.4);
  await expect(drawingRows(b.page)).toHaveCount(2, { timeout: 1000 });
  expect(connections).toEqual([]);
  // 持有連線的分頁關掉後，由另一頁接手
  await a.page.close();
  await expect.poll(() => connections.length).toBe(1);
  await a.context.close();
});

test("離線畫的線：顯示待送，關分頁後由下一個分頁補送", async ({ browser }) => {
  const a = await device(browser, "2454");
  a.mock.offline = true;
  await drawTrendLine(a.page);
  await expect(sync(a.page)).toHaveText("離線，待送 1 筆");
  expect(await serverItems(a.page, "2454")).toEqual([]);
  await a.page.close();
  const b = await device(browser, "2454", a.context);
  await expect(drawingRows(b.page)).toHaveCount(1);
  await expect(sync(b.page)).toHaveText("線條已儲存");
  expect(await serverItems(b.page, "2454")).toHaveLength(1);
  await a.context.close();
});

test("離線期間兩邊改同一條：採伺服器版本並提示，可用我的覆蓋", async ({ browser }) => {
  const a = await device(browser, "2330");
  const b = await device(browser, "2330");
  await drawTrendLine(a.page);
  await expect(drawingRows(b.page)).toHaveCount(1);
  await expect(sync(a.page)).toHaveText("線條已儲存");

  a.mock.offline = true;
  await drawingMain(a.page).click();
  await pickDash(a.page, "點線");
  await expect(sync(a.page)).toHaveText("離線，待送 1 筆");
  await drawingMain(b.page).click();
  await pickDash(b.page, "虛線");
  await expect(sync(b.page)).toHaveText("線條已儲存");

  a.mock.offline = false;
  await expect(a.page.getByRole("alert")).toContainText("已在別處修改", { timeout: 10_000 });
  await expect(styleBar(a.page).getByRole("button", { name: "線型：虛線" })).toBeVisible();
  await a.page.getByRole("button", { name: "用我的覆蓋" }).click();
  await expect(styleBar(b.page).getByRole("button", { name: "線型：點線" })).toBeVisible({ timeout: 2000 });
  await expect(a.page.getByRole("alert")).toHaveCount(0);
  await a.context.close();
  await b.context.close();
});

test("換人登入：前一個人沒送完的線條不會進別人的帳號，等他登入才補送", async ({ browser }) => {
  const a = await device(browser, "2454", undefined, "second");
  a.mock.offline = true;
  await drawTrendLine(a.page);
  await expect(sync(a.page)).toHaveText("離線，待送 1 筆");
  await a.page.close();

  const b = await device(browser, "2454", a.context, "fourth");
  await expect(sync(b.page)).toHaveText("線條已儲存");
  await expect(drawingRows(b.page)).toHaveCount(0);
  expect(await serverItems(b.page, "2454")).toEqual([]);
  await b.page.close();

  const again = await device(browser, "2454", a.context, "second");
  await expect(drawingRows(again.page)).toHaveCount(1);
  await expect(sync(again.page)).toHaveText("線條已儲存");
  expect(await serverItems(again.page, "2454")).toHaveLength(1);
  await a.context.close();
});
