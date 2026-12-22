/** 觀察清單、詳情卡與標的搜尋（計畫書 §1.5）。 */
import { expect, test, type Page } from "@playwright/test";

import type { Watchlist } from "../../../src/data";
import { area, mockShell, openShell, waitForChart, type ShellMock } from "./shell_mock";

const section = (n: number, name: string, symbols: string[]) => ({ id: `${n}0000000-0000-4000-8000-000000000001`, name, symbols });

function seed(mock: ShellMock, changes: Partial<Watchlist> = {}): string {
  const id = "9b2c4e6f-8a1d-4f3b-9c5e-7d1a2b3c4d5e";
  mock.watchlists.set(id, { id, name: "核心持股", symbols: ["2330", "2317", "2303"], updated_at: "2026-12-20T20:00:00+08:00", ...changes });
  return id;
}
const row = (page: Page, symbol: string) => page.locator(`li[data-symbol="${symbol}"]`);
const order = (page: Page) => page.locator("li[data-symbol]").evaluateAll((nodes) => nodes.map((n) => (n as HTMLElement).dataset.symbol));

test("行情欄位與排序：三態循環，只影響顯示", async ({ page }) => {
  const mock = await mockShell(page);
  const id = seed(mock, { symbols: ["2330", "9999", "2317", "2303"] });
  await openShell(page);
  // 假行情：2330 +1.5（最高）、9999 查無
  await expect(row(page, "2330")).toContainText("101.5");
  await expect(row(page, "2330")).toContainText("+1.50%");
  await expect(row(page, "9999")).toContainText("—");
  const sort = page.getByRole("group", { name: "排序" }).getByRole("button", { name: /漲跌幅/ });
  await sort.click();
  await expect(sort).toHaveAttribute("data-sort", "descending");
  expect((await order(page))[0]).toBe("2330");
  expect((await order(page)).at(-1)).toBe("9999");
  await sort.click();
  await expect(sort).toHaveAttribute("data-sort", "ascending");
  expect((await order(page)).at(-1)).toBe("9999");
  expect((await order(page)).at(-2)).toBe("2330");
  await sort.click();
  await expect.poll(() => order(page)).toEqual(["2330", "9999", "2317", "2303"]);
  expect(mock.watchlists.get(id)?.symbols).toEqual(["2330", "9999", "2317", "2303"]);
  expect(mock.calls.filter((c) => c.startsWith("quotes"))).toEqual(["quotes 2330,9999,2317,2303"]);
  expect(mock.pageErrors).toEqual([]);
});

test("↑↓ 與空白鍵切換標的，圖表上與清單內都可用；輸入框中不觸發", async ({ page }) => {
  const mock = await mockShell(page);
  seed(mock);
  await openShell(page);
  await page.keyboard.press("ArrowDown");
  await waitForChart(page, "2317");
  await page.keyboard.press("Space");
  await waitForChart(page, "2303");
  await page.keyboard.press("Shift+Space");
  await waitForChart(page, "2317");
  await row(page, "2330").getByRole("button").first().click();
  await waitForChart(page, "2330");
  await page.keyboard.press("ArrowDown");
  await waitForChart(page, "2317");
  await expect(row(page, "2317").getByRole("button").first()).toBeFocused();
  await page.keyboard.press("Space");
  await waitForChart(page, "2303");
  await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).focus();
  await page.keyboard.press("Space");
  await expect(area(page)).toHaveAttribute("data-symbol", "2303");
  expect(mock.pageErrors).toEqual([]);
});

test("分組：新增、拖入、收合、改名、刪除後標的保留，重整後還原", async ({ page }) => {
  const mock = await mockShell(page);
  const id = seed(mock);
  await openShell(page);
  await page.getByRole("button", { name: "清單選單" }).click();
  await page.getByRole("menuitemradio", { name: "新增分組" }).click();
  await page.getByRole("textbox", { name: "分組名稱" }).fill("半導體");
  await page.getByRole("button", { name: "確定" }).click();
  const head = page.locator(".section-head");
  await expect(head).toContainText("半導體");
  await row(page, "2330").dragTo(head, { targetPosition: { x: 60, y: 24 } });
  await expect(page.getByRole("list", { name: "半導體" }).getByRole("listitem")).toHaveCount(1);
  // 拖曳不算點選
  await expect(area(page)).toHaveAttribute("data-symbol", "2330");
  await row(page, "2303").dragTo(row(page, "2330"), { targetPosition: { x: 60, y: 6 } });
  await expect.poll(() => mock.watchlists.get(id)?.sections?.[0]?.symbols).toEqual(["2303", "2330"]);
  expect(mock.watchlists.get(id)?.symbols).toEqual(["2317", "2303", "2330"]);

  await head.getByRole("button", { name: /半導體 2/ }).click();
  await expect(page.getByRole("list", { name: "半導體" })).toHaveCount(0);
  await expect.poll(() => mock.watchlists.get(id)?.sections?.[0]?.collapsed).toBe(true);
  await page.reload();
  await waitForChart(page, "2330");
  await expect(head).toContainText("半導體");
  expect(await order(page)).toEqual(["2317"]);

  await head.hover();
  await page.getByRole("button", { name: "分組「半導體」選單" }).click();
  await page.getByRole("menuitemradio", { name: "分組改名" }).click();
  await page.getByRole("textbox", { name: "分組名稱" }).fill("晶圓");
  await page.keyboard.press("Enter");
  await expect(head).toContainText("晶圓");
  await page.getByRole("button", { name: "分組「晶圓」選單" }).click();
  await page.getByRole("menuitemradio", { name: "刪除分組" }).click();
  await expect.poll(() => mock.watchlists.get(id)).not.toHaveProperty("sections");
  expect(mock.watchlists.get(id)?.symbols).toEqual(["2317", "2303", "2330"]);
  expect(mock.pageErrors).toEqual([]);
});

test("清單選單：改名、複製、切換；Esc 取消拖曳", async ({ page }) => {
  const mock = await mockShell(page);
  seed(mock, { sections: [section(1, "半導體", ["2330"])] });
  await openShell(page);
  await page.getByRole("button", { name: "清單選單" }).click();
  await page.getByRole("menuitemradio", { name: "複製清單" }).click();
  await expect(page.getByRole("button", { name: "切換清單" })).toHaveText("核心持股 複本");
  await expect.poll(() => mock.watchlists.size).toBe(2);
  await page.getByRole("button", { name: "清單選單" }).click();
  await page.getByRole("menuitemradio", { name: "改名" }).click();
  await page.getByRole("textbox", { name: "清單名稱" }).fill("短線");
  await page.keyboard.press("Enter");
  await expect.poll(() => [...mock.watchlists.values()].map((w) => w.name)).toEqual(["核心持股", "短線"]);

  const from = await row(page, "2303").boundingBox();
  const to = await row(page, "2330").boundingBox();
  if (!from || !to) throw new Error("找不到列");
  await page.mouse.move(from.x + 60, from.y + 20);
  await page.mouse.down();
  await page.mouse.move(to.x + 60, to.y + 5, { steps: 5 });
  await expect(page.locator(".drop-line")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await expect(page.locator(".drop-line")).toHaveCount(0);
  expect(await order(page)).toEqual(["2317", "2303", "2330"]);

  await page.getByRole("button", { name: "切換清單" }).click();
  await page.getByRole("menuitemradio", { name: "核心持股" }).click();
  await expect(page.getByRole("button", { name: "切換清單" })).toHaveText("核心持股");
  expect(mock.pageErrors).toEqual([]);
});

test("詳情卡：行情、區間、籌碼、市值與日期；可收合並記住", async ({ page }) => {
  const mock = await mockShell(page);
  seed(mock);
  await openShell(page);
  const card = page.getByRole("region", { name: "標的詳情" });
  await expect(card.getByTestId("detail-date")).toContainText("2008-04-18");
  await expect(card.getByTestId("detail-close")).toHaveText((await page.getByTestId("last-price").textContent()) ?? "?");
  await expect(card).toContainText(/量比（30 日均量）\d+\.\d{2} 倍/);
  await expect(card.getByRole("img", { name: /52 週區間（前復權）：最低/ })).toBeVisible();
  await expect(card.getByRole("row", { name: /外資/ })).toContainText("+4,234");
  await expect(card.getByRole("row", { name: /合計/ })).toContainText("+3,669");
  await expect(card.getByRole("row", { name: /融資/ }).last()).toContainText("25,480");
  await expect(card.getByRole("row", { name: /融資/ }).last()).toContainText("+270");
  await expect(card).toContainText("兆");
  await page.getByRole("button", { name: "收合詳情" }).click();
  await page.reload();
  await waitForChart(page, "2330");
  await expect(page.getByRole("button", { name: "展開詳情" })).toBeVisible();
  await expect(card.getByTestId("detail-close")).toHaveCount(0);
  expect(mock.pageErrors).toEqual([]);
});

test("直接打代碼開始搜尋；市場篩選、最近看過、點選結果", async ({ page }) => {
  const mock = await mockShell(page);
  seed(mock);
  await openShell(page);
  const search = page.getByRole("combobox", { name: "搜尋代碼或名稱" });
  await page.keyboard.type("2317");
  await expect(search).toBeFocused();
  await expect(search).toHaveValue("2317");
  await page.keyboard.press("Enter");
  await waitForChart(page, "2317");
  await expect(search).not.toBeFocused();

  await page.keyboard.press("/");
  await expect(page.getByText("最近看過")).toBeVisible();
  await expect(page.getByRole("option").first()).toContainText("2330");
  await search.fill("元大");
  await page.getByRole("group", { name: "市場" }).getByRole("button", { name: "上市" }).click();
  await expect(page.getByText("找不到符合的標的")).toBeVisible();
  await expect(search).toBeFocused();
  await page.getByRole("group", { name: "市場" }).getByRole("button", { name: "上櫃" }).click();
  await expect(page.getByRole("option")).toContainText(["00679B"]);
  await expect(page.getByRole("option")).toContainText(["上櫃・上櫃ETF"]);
  await page.getByRole("group", { name: "市場" }).getByRole("button", { name: "全部" }).click();
  await search.fill("聯電");
  await page.getByRole("option").first().click();
  await waitForChart(page, "2303");

  // 其他輸入框裡打字不會跳去搜尋
  await page.getByRole("button", { name: "加入標的" }).click();
  await expect(page.getByRole("textbox", { name: "要加入的標的" })).toBeFocused();
  await page.keyboard.type("24");
  await expect(search).toHaveValue("");
  await page.keyboard.press("Enter");
  await expect.poll(() => [...mock.watchlists.values()][0]?.symbols).toEqual(["2330", "2317", "2303", "2454"]);
  expect(mock.pageErrors).toEqual([]);
});

test("輸入法組字：Enter 屬於輸入法，組字中沒有結果時保留上一批", async ({ page }) => {
  await mockShell(page);
  await openShell(page);
  const search = page.getByRole("combobox", { name: "搜尋代碼或名稱" });
  await search.fill("聯");
  await expect(page.getByRole("option")).toHaveCount(2);
  const session = await page.context().newCDPSession(page);
  await session.send("Input.imeSetComposition", { text: "ㄉㄧ", selectionStart: 2, selectionEnd: 2 });
  await expect(search).toHaveValue("聯ㄉㄧ");
  await expect(page.getByRole("option")).toHaveCount(2);
  await search.dispatchEvent("keydown", { key: "Enter", isComposing: true });
  await expect(area(page)).toHaveAttribute("data-symbol", "2330");
  await session.send("Input.insertText", { text: "電" });
  await expect(page.getByRole("option")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await waitForChart(page, "2303");
});

test("500 檔：一次查完行情，連續捲動不掉到 30 fps 以下", async ({ page }) => {
  const mock = await mockShell(page);
  const symbols = Array.from({ length: 500 }, (_, i) => String(1101 + i));
  seed(mock, { symbols });
  await openShell(page);
  await expect(row(page, "1101")).toContainText("%");
  await expect(page.locator("li[data-symbol]")).toHaveCount(500);
  expect(mock.calls.filter((c) => c.startsWith("quotes"))).toHaveLength(1);
  const frames = await page.locator(".watch-list").evaluate(async (node) => {
    const times: number[] = [];
    let last = performance.now();
    for (let i = 0; i < 60; i++) {
      node.scrollTop += 300;
      await new Promise(requestAnimationFrame);
      const now = performance.now();
      times.push(now - last);
      last = now;
    }
    return times.slice(1).sort((a, b) => a - b);
  });
  const median = frames[Math.floor(frames.length / 2)] ?? Infinity;
  process.stdout.write(`  [scroll] 500 檔每格捲 300px：中位 ${median.toFixed(1)} ms，最差 ${frames.at(-1)?.toFixed(1)} ms\n`);
  expect(median).toBeLessThan(33);
});

test.describe("手機", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("底部抽屜：點列切換、拖把手換序、刪除鈕一直看得到，詳情預設收合", async ({ page }) => {
    const mock = await mockShell(page);
    const id = seed(mock);
    await openShell(page);
    await page.getByRole("tab", { name: "自選" }).tap();
    await expect(row(page, "2317")).toContainText("%");
    await expect(page.getByRole("button", { name: "展開詳情" })).toBeVisible();
    await expect(page.getByRole("button", { name: "移除 2317" })).toHaveCSS("opacity", "1");
    await row(page, "2317").getByRole("button").first().tap();
    await waitForChart(page, "2317");

    const from = await row(page, "2303").locator(".grip").boundingBox();
    const to = await row(page, "2330").boundingBox();
    if (!from || !to) throw new Error("找不到列");
    const touch = await page.context().newCDPSession(page);
    const x = from.x + 10;
    const at = (type: string, y?: number) => touch.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: y === undefined ? [] : [{ x, y }] });
    await at("touchStart", from.y + 20);
    for (const y of [from.y, to.y + 30, to.y + 5]) await at("touchMove", y);
    await expect(page.locator(".drop-line")).toBeVisible();
    await at("touchEnd");
    await expect.poll(() => mock.watchlists.get(id)?.symbols).toEqual(["2303", "2330", "2317"]);

    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    expect(mock.pageErrors).toEqual([]);
  });
});
