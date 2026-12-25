/** 燈號、系統頁、斷線與行動寬度。 */
import { expect, test } from "@playwright/test";

import { HOSTILE, status } from "./shell_fixtures";
import { area, mockShell, openShell, OWNER, switchTo, openTab, waitForChart } from "./shell_mock";

test("紅燈：狀態列與系統頁顯示；run_id 可點到日誌；內容一律當文字", async ({ page }) => {
  const mock = await mockShell(page);
  mock.status = status("red");
  mock.truncated = true;
  await openShell(page);
  const light = page.getByTestId("status-light");
  await expect(light).toHaveText("系統異常");
  await expect(page.getByRole("contentinfo")).toContainText("margin 2026-12-17 超過截止仍未成功");

  await light.click();
  await expect(page.getByRole("region", { name: "總覽" })).toContainText("job_failed");
  await expect(page.getByRole("region", { name: "告警" })).toContainText("超過截止 23:30 仍未成功");
  await expect(page.getByRole("region", { name: "工作紀錄" })).toContainText("MI_INDEX 尚未公告");

  await page.getByRole("region", { name: "總覽" }).getByRole("link", { name: "r-20261217-margin-08" }).click();
  await expect(page.getByRole("textbox", { name: "run_id" })).toHaveValue("r-20261217-margin-08");
  await expect.poll(() => mock.calls.some((c) => c.startsWith("logs?run_id=r-20261217-margin-08"))).toBe(true);
  const logs = page.getByRole("region", { name: "日誌" });
  await expect(logs).toContainText("已截斷");
  await expect(logs.getByRole("list", { name: "日誌事件" }).getByRole("listitem")).toHaveCount(2);
  await expect(logs).toContainText(HOSTILE);
  await expect(page.locator(".system img")).toHaveCount(0);
  expect(await page.evaluate(() => (window as { __pwned?: number }).__pwned)).toBeUndefined();

  await logs.getByRole("combobox", { name: "工作" }).selectOption("margin");
  await expect(logs.getByRole("list", { name: "日誌事件" }).getByRole("listitem")).toHaveCount(1);
  expect(mock.calls.some((c) => c.startsWith("logs?") && c.includes("job=margin"))).toBe(true);
  await logs.getByRole("combobox", { name: "等級" }).selectOption("ERROR");
  await expect.poll(() => mock.calls.some((c) => c.startsWith("logs?") && c.includes("level=ERROR"))).toBe(true);
  await page.getByRole("region", { name: "工作紀錄" }).getByRole("combobox", { name: "狀態" }).selectOption("failed");
  await expect.poll(() => mock.calls.includes("jobs?state=failed")).toBe(true);

  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "看盤" }).click();
  await expect(area(page)).toBeVisible();
  await expect(area(page).locator("canvas").first()).toBeVisible();
  expect(mock.pageErrors).toEqual([]);
});

test("API 斷線：顯示無法連線、不沿用綠燈；恢復後自動補讀", async ({ page }) => {
  await page.clock.install();
  const mock = await mockShell(page);
  await openShell(page);
  const light = page.getByTestId("status-light");
  await expect(light).toHaveText("系統正常");

  mock.offline = true;
  await page.clock.runFor(31_000);
  await expect(light).toContainText("無法連線到伺服器");
  await expect(page.getByRole("contentinfo")).not.toContainText("系統正常");
  await expect(page.getByRole("contentinfo")).not.toContainText("資料至");
  // 快取過的標的仍看得到，標明離線
  await switchTo(page, "2317", "2317").catch(() => {});
  await expect(page.getByRole("alert")).toContainText("連不上伺服器");
  await switchTo(page, "2330", "2330");
  await expect(page.getByLabel("最新行情")).toContainText("離線快取");

  mock.offline = false;
  await page.clock.runFor(31_000);
  await expect(light).toHaveText("系統正常");
  await switchTo(page, "2317", "2317");
  expect(mock.pageErrors.filter((m) => !m.includes("Failed to load resource"))).toEqual([]);
});

test("伺服器完全連不上時開啟：以上次登入的人開畫面，清單與版面標明未載入", async ({ page }) => {
  const mock = await mockShell(page);
  mock.offline = true;
  await page.addInitScript((user) => localStorage.setItem("kstock.account", JSON.stringify(user)), OWNER);
  await page.goto("/");
  await expect(page.getByTestId("status-light")).toContainText("無法連線到伺服器");
  await expect(area(page)).toHaveAttribute("data-status", "error");
  await expect(page.getByText("版面未載入，變更不會儲存")).toBeVisible();
  await expect(page.getByText("自選清單無法載入")).toBeVisible();
  mock.offline = false;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await waitForChart(page, "2330");
  await expect(page.getByText("版面未載入，變更不會儲存")).toHaveCount(0);
});

test.describe("手機 390×844", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });
  const overflow = () => {
    const widest = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
    return widest - window.innerWidth;
  };

  test("沒有水平捲動、繪圖工具隱藏、側欄以抽屜開關", async ({ page }) => {
    const mock = await mockShell(page);
    mock.status = status("red");
    await openShell(page);
    expect(await page.evaluate(overflow)).toBeLessThanOrEqual(0);
    await expect(page.getByRole("toolbar", { name: "繪圖工具" })).toBeHidden();
    await expect(page.getByRole("button", { name: /^加入 / })).toBeHidden();

    await page.getByRole("tab", { name: "自選" }).click();
    await page.getByRole("button", { name: "加入標的" }).click();
    await expect(page.getByRole("list", { name: "可加入的標的" }).getByRole("button", { name: "加入 2330" })).toBeVisible();
    await page.keyboard.press("Escape");
    await page.getByRole("tab", { name: "指標" }).click();
    await expect(page.getByRole("button", { name: "新增指標" })).toBeVisible();
    expect(await page.evaluate(overflow)).toBeLessThanOrEqual(0);
    await page.getByRole("tab", { name: "指標" }).click();
    await expect(page.getByRole("button", { name: "新增指標" })).toBeHidden();

    const chart = await area(page).boundingBox();
    expect(chart?.height).toBeGreaterThan(400);
    await page.getByTestId("status-light").click();
    await expect(page.getByRole("region", { name: "日誌" })).toBeVisible();
    expect(await page.evaluate(overflow)).toBeLessThanOrEqual(0);
    expect(mock.pageErrors).toEqual([]);
  });
});

test("1280 寬沒有水平捲動，深淺色主題可切換且保留", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await mockShell(page);
  await openShell(page);
  await openTab(page, "指標");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1280);
  await page.getByRole("button", { name: "切換深淺色主題" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
