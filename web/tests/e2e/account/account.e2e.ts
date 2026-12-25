/** 登入、登出、換人、改密碼、離線開啟與偏好跟著帳號：帳號與偏好走真實後端，行情與版面用假 API。 */
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";

import { synthetic } from "../chart_mock";
import { area, mockShell, OWNER, openShell, waitForChart, type ShellMock } from "../shell/shell_mock";
import { PASSWORD, PORT, REAL_HEADER } from "../vite.config";

const form = (page: Page) => page.getByRole("form", { name: "登入" });

/** 帳號與偏好改走真實後端。 */
async function openPage(context: BrowserContext): Promise<{ page: Page; mock: ShellMock }> {
  const page = await context.newPage();
  const mock = await mockShell(page, [synthetic("2330", 600, 250)]);
  await page.route(/\/api\/v2\/(auth|user\/preferences)\//, (route) =>
    route.continue({ headers: { ...route.request().headers(), [REAL_HEADER]: "1" } }),
  );
  await page.route(/\/(api\/v2|serve)\//, (route) => (mock.offline ? route.abort("connectionrefused") : route.fallback()));
  return { page, mock };
}

const newContext = (browser: Browser) => browser.newContext({ baseURL: `http://127.0.0.1:${PORT}`, viewport: { width: 1280, height: 720 } });

async function logIn(page: Page, username: string, password = PASSWORD): Promise<void> {
  await form(page).getByLabel("帳號").fill(username);
  await form(page).getByLabel("密碼").fill(password);
  await form(page).getByRole("button", { name: "登入" }).click();
}

async function accountMenu(page: Page, item: string): Promise<void> {
  await page.getByRole("button", { name: "帳號", exact: true }).click();
  await page.getByRole("menuitem", { name: item }).click();
}

const theme = (page: Page) => page.evaluate(() => document.documentElement.dataset.theme);

test("沒登入只看得到登入畫面；密碼錯誤有說明，登入後進看盤", async ({ browser }) => {
  const context = await newContext(browser);
  const { page } = await openPage(context);
  await page.goto("/");
  await expect(form(page)).toBeVisible();
  await expect(area(page)).toHaveCount(0);
  await logIn(page, "second", "wrong-password");
  await expect(form(page).getByRole("alert")).toContainText("帳號或密碼");
  await logIn(page, "second");
  await waitForChart(page, "2330");
  await page.reload();
  await waitForChart(page, "2330");
  await context.close();
});

test("登出或換人登入：同一瀏覽器的其他分頁跟著換", async ({ browser }) => {
  const context = await newContext(browser);
  const [first, second] = [(await openPage(context)).page, (await openPage(context)).page];
  await first.goto("/");
  await logIn(first, "owner");
  await waitForChart(first, "2330");
  await second.goto("/");
  await waitForChart(second, "2330");

  await accountMenu(first, "登出");
  await expect(form(first)).toBeVisible();
  await expect(form(second)).toBeVisible();

  await logIn(second, "second");
  await waitForChart(second, "2330");
  await waitForChart(first, "2330");
  await first.getByRole("button", { name: "帳號", exact: true }).click();
  await expect(first.getByRole("menu")).toContainText("second");
  await context.close();
});

test("偏好跟著帳號到另一台裝置，別人看不到", async ({ browser }) => {
  const [here, there] = [await newContext(browser), await newContext(browser)];
  const a = (await openPage(here)).page;
  await a.goto("/");
  await logIn(a, "owner");
  await waitForChart(a, "2330");
  const before = await theme(a);
  await a.getByRole("button", { name: "切換深淺色主題" }).click();
  const chosen = await theme(a);
  expect(chosen).not.toBe(before);
  // 登出前會把還沒送出的偏好送完
  await accountMenu(a, "登出");
  await expect(form(a)).toBeVisible();

  const b = (await openPage(there)).page;
  await b.goto("/");
  await logIn(b, "owner");
  await waitForChart(b, "2330");
  expect(await theme(b)).toBe(chosen);

  await logIn(a, "second");
  await waitForChart(a, "2330");
  expect(await theme(a)).toBe(before);
  await here.close();
  await there.close();
});

test("變更密碼：這裡不用重新登入，其他裝置要", async ({ browser }) => {
  const [here, there] = [await newContext(browser), await newContext(browser)];
  const [a, b] = [(await openPage(here)).page, (await openPage(there)).page];
  for (const page of [a, b]) {
    await page.goto("/");
    await logIn(page, "third");
    await waitForChart(page, "2330");
  }
  await accountMenu(a, "變更密碼");
  const dialog = a.getByRole("dialog", { name: "變更密碼" });
  const change = async (current: string, next: string, again = next) => {
    await dialog.getByLabel("目前的密碼").fill(current);
    await dialog.getByLabel(/^新密碼/).fill(next);
    await dialog.getByLabel("再輸入一次新密碼").fill(again);
    await dialog.getByRole("button", { name: "變更密碼" }).click();
  };
  await change(PASSWORD, "third-password", "third-passwore");
  await expect(dialog.getByRole("alert")).toContainText("兩次輸入的新密碼不同");
  await change("wrong-password", "third-password");
  await expect(dialog.getByRole("alert")).toContainText("密碼");
  await change(PASSWORD, "third-password");
  await expect(dialog).toHaveCount(0);
  await a.reload();
  await waitForChart(a, "2330");
  await b.reload();
  await expect(form(b)).toBeVisible();
  await logIn(b, "third", "third-password");
  await waitForChart(b, "2330");
  await here.close();
  await there.close();
});

test("連不上伺服器：以上次登入的人開啟；從沒登入過則顯示無法連線", async ({ browser }) => {
  const context = await newContext(browser);
  const { page, mock } = await openPage(context);
  mock.offline = true;
  await page.goto("/");
  await expect(form(page).getByRole("alert")).toHaveText("無法連線到伺服器");
  mock.offline = false;
  await logIn(page, "second");
  await waitForChart(page, "2330");
  mock.offline = true;
  await page.reload();
  await page.getByRole("button", { name: "帳號", exact: true }).click();
  await expect(page.getByRole("menu")).toContainText("second");
  await context.close();
});

test("一般使用者的系統頁只有總覽，也不去要管理者的資料", async ({ page }) => {
  const mock = await mockShell(page, undefined, { user: { ...OWNER, username: "second", role: "member" } });
  await openShell(page);
  await page.getByRole("link", { name: "系統", exact: true }).click();
  await expect(page.getByRole("region", { name: "總覽" })).toBeVisible();
  for (const name of ["告警", "工作紀錄", "日誌"]) await expect(page.getByRole("region", { name })).toHaveCount(0);
  await expect(page.getByText("只有管理者可以查看")).toBeVisible();
  expect(mock.calls.filter((call) => /^(jobs|alerts|logs)/.test(call))).toEqual([]);
  expect(mock.pageErrors).toEqual([]);
});
