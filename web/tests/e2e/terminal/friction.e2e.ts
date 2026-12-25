/** 日常操作的順手度：移除可復原、滑鼠與鍵盤接得上、網址記住標的、一鍵加自選、回測表單帶入。 */
import { readFileSync, readdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import type { Watchlist } from "../../../src/data";
import { area, drawTrendLine, drawingRows, mockShell, openShell, OWNER, switchTo, waitForChart, type ShellMock } from "../shell/shell_mock";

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

test("垃圾桶：線條與指標可分開或一起移除，鎖定的線預設留著，一次復原", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const lines = () => mock.drawings.get("2330")?.items.length ?? 0;
  const indicators = () => [...mock.layouts.values()][0]?.indicators.length;
  const trash = page.getByRole("button", { name: "移除線條與指標" });
  const item = (name: string | RegExp) => page.getByRole("menu", { name: "移除線條與指標" }).getByRole("menuitem", { name });
  const locked = page.getByRole("menuitemcheckbox", { name: /連同鎖定的線/ });
  for (const y of [0.2, 0.4]) await drawTrendLine(page, y);
  await drawingRows(page).first().hover();
  await drawingRows(page).first().getByRole("button", { name: "鎖定 趨勢線" }).click();
  await page.keyboard.press("Escape"); // 取消選取
  await expect.poll(lines).toBe(2);

  await trash.click();
  const total = Number(/\d+/.exec((await item(/^移除 \d+ 個指標$/).textContent()) ?? "")?.[0]);
  expect(total).toBeGreaterThan(0);
  await item(`移除 1 條線和 ${total} 個指標`).click();
  await expect(drawingRows(page)).toHaveCount(1);
  await expect(legend(page)).not.toContainText("SMA 20");
  await expect.poll(indicators).toBe(0);
  await expect(page.getByRole("status").filter({ hasText: `已移除 1 條線、${total} 個指標，保留 1 條已鎖定的線` })).toBeVisible();
  await page.keyboard.press("Control+z");
  await expect(drawingRows(page)).toHaveCount(2);
  await expect(legend(page)).toContainText("SMA 20");
  await expect.poll(lines).toBe(2);
  await expect.poll(indicators).toBe(total);

  // 開關切換後選單不收合，條數跟著變
  await trash.click();
  await locked.click();
  await expect(locked).toHaveAttribute("aria-checked", "true");
  await item("移除 2 條線").first().click();
  await expect(drawingRows(page)).toHaveCount(0);
  await expect(legend(page)).toContainText("SMA 20");
  // 換了標的，通知裡的復原仍套回原本那一檔
  await switchTo(page, "2317", "2317");
  await undo(page).click();
  await expect.poll(lines).toBe(2);
  await expect(drawingRows(page)).toHaveCount(0);

  // 沒有線條時仍可只移除指標；頂欄的復原也有效
  await trash.click();
  await expect(item("移除 0 條線").first()).toBeDisabled();
  await item(`移除 ${total} 個指標`).first().click();
  await expect(legend(page)).not.toContainText("SMA 20");
  await page.getByRole("button", { name: "復原", exact: true }).first().click();
  await expect(legend(page)).toContainText("SMA 20");
  await switchTo(page, "2330", "2330");
  await expect(drawingRows(page)).toHaveCount(2);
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
  await page.evaluate((key) => localStorage.setItem(key, '{"symbol":"2330"}'), `kstock.session:${OWNER.user_id}`);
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

test("回測表單帶入目前標的與近 5 年；改過的欄位不再跟著變", async ({ page }) => {
  await mockShell(page);
  const folder = new URL("../../../../contracts/examples/api/strategies_v1/", import.meta.url);
  const file = readdirSync(folder).find((name) => name.startsWith("valid_")) as string;
  await page.route("**/api/v2/strategies", (route) => route.fulfill({ json: JSON.parse(readFileSync(new URL(file, folder), "utf-8")) as object }));
  await openShell(page);
  const goto = (name: string) => page.getByRole("link", { name, exact: true }).click();
  await goto("回測");
  const [code, start, end] = ["股票代碼", "起始日", "結束日"].map((name) => page.getByLabel(name));
  if (!code || !start || !end) throw new Error("找不到欄位");
  await expect(code).toHaveValue("2330");
  const last = await end.inputValue();
  expect(last).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  await expect(start).toHaveValue(`${Number(last.slice(0, 4)) - 5}${last.slice(4)}`);

  await goto("看盤");
  await switchTo(page, "2317", "2317");
  await goto("回測");
  await expect(code).toHaveValue("2317");
  await code.fill("2303");
  await goto("看盤");
  await switchTo(page, "2330", "2330");
  await goto("回測");
  await expect(code).toHaveValue("2303");
});

test("狀態列用白話說明採集停止", async ({ page }) => {
  const mock = await mockShell(page);
  mock.status = { ...mock.status, overall: "red", reasons: [{ rule: "heartbeat_stale", light: "red", detail: "collector 心跳已 354 秒未更新" }] };
  await openShell(page);
  await expect(page.getByLabel("系統狀態")).toContainText("已有的資料照常可看，但不會自動更新");
});

test("跳到日期：區間預設的起日是畫面上看得到的第一根", async ({ page }) => {
  await mockShell(page);
  await openShell(page);
  const waiting = page.waitForEvent("download");
  await page.getByRole("button", { name: "匯出" }).click();
  await page.getByRole("menuitem", { name: "下載 CSV（畫面範圍）" }).click();
  const first = readFileSync(await (await waiting).path(), "utf-8").split("\r\n")[1]?.split(",")[0];
  expect(first).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  await page.keyboard.press("Alt+g");
  const dialog = page.getByRole("dialog", { name: "跳到日期" });
  await dialog.getByText("區間", { exact: false }).first().click();
  await expect(dialog.getByLabel("起日")).toHaveValue(first as string);
});
