/** 設計文件 §2.1 情境 1、2、6，以及鍵盤與多分頁合併。 */
import { expect, test } from "@playwright/test";

import { area, clickAt, drawingMain, drawingRows, drawTrendLine, mockShell, openLayouts, openShell, styleBar, switchTo, openTab, waitForChart } from "./shell_mock";

test("第一次開啟：預設 2330、日K、SMA＋成交量，版面建立在伺服器", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await expect(area(page)).toHaveAttribute("data-interval", "1d");
  await expect.poll(() => [...mock.layouts.values()].map((l) => l.indicators.map((i) => i.id))).toEqual([["sma", "vol_ma"]]);
  await expect(page.getByTestId("status-light")).toHaveText("系統正常");
  await expect(page.getByRole("contentinfo")).toContainText("資料至 2026-12-18");
  await expect(page.getByTestId("last-price")).not.toHaveText("—");
  expect(mock.pageErrors).toEqual([]);
});

test("情境 1：重整後還原標的、版面與線條", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await switchTo(page, "鴻", "2317");
  await page.getByRole("button", { name: "週", exact: true }).click();
  await page.getByRole("button", { name: "前復權" }).click();
  await openTab(page, "指標");
  await page.getByRole("button", { name: "新增指標" }).click();
  await page.getByRole("searchbox", { name: "搜尋指標" }).fill("macd");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  const applied = page.getByRole("list", { name: "已套用指標" });
  await applied.getByRole("button", { name: "設定 SMA 20" }).click();
  await page.getByRole("spinbutton", { name: "天數" }).fill("34");
  await page.getByRole("button", { name: "確定" }).click();
  await drawTrendLine(page);
  await expect.poll(() => mock.drawings.get("2317")?.items.length).toBe(1);
  await expect.poll(() => [...mock.layouts.values()][0]?.indicators.map((i) => [i.id, i.params.n])).toContainEqual(["sma", 34]);
  const saved = mock.drawings.get("2317");

  await page.reload();
  await waitForChart(page, "2317");
  await expect(area(page)).toHaveAttribute("data-interval", "1w");
  await expect(area(page)).toHaveAttribute("data-adjust", "forward");
  await openTab(page, "指標");
  await expect(applied.getByRole("listitem")).toHaveCount(3);
  await expect(applied.getByRole("listitem").first()).toContainText("SMA 34");
  await openTab(page, "物件");
  await expect(drawingRows(page)).toHaveCount(1);
  await expect(drawingRows(page)).toContainText(saved?.items[0]?.points[0]?.time ?? "?");
  expect(mock.drawings.get("2317")).toEqual(saved);
  expect(mock.pageErrors).toEqual([]);
});

test("剛改完就重整（來不及送出）：版面改動仍保留", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await expect.poll(() => mock.layouts.size).toBe(1);
  await page.getByRole("button", { name: "月", exact: true }).click();
  await page.reload();
  await waitForChart(page, "2330");
  await expect(area(page)).toHaveAttribute("data-interval", "1mo");
  await expect.poll(() => [...mock.layouts.values()][0]?.interval).toBe("1mo");
});

test("localStorage 不能用（私密模式）也能開啟", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", {
      get() {
        throw new DOMException("denied", "SecurityError");
      },
    });
  });
  const mock = await mockShell(page);
  await openShell(page);
  await switchTo(page, "2317", "2317");
  expect(mock.pageErrors).toEqual([]);
});

test("情境 2：切換標的前的線條立即存檔，切回來還在", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await drawTrendLine(page);
  // 不等自動儲存的去抖時間就切走
  await switchTo(page, "2317", "2317");
  await expect.poll(() => mock.drawings.get("2330")?.items.length, { timeout: 500 }).toBe(1);
  await openTab(page, "物件");
  await expect(drawingRows(page)).toHaveCount(0);
  await switchTo(page, "2330", "2330");
  await expect(drawingRows(page)).toHaveCount(1);
  expect(mock.pageErrors).toEqual([]);
});

test("情境 6：自選股新增、刪除、排序，重整後保留", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const rows = page.getByRole("list", { name: "自選股" }).getByRole("listitem");
  const row = (symbol: string) => page.locator(`li[data-symbol="${symbol}"]`);
  await page.getByRole("button", { name: "加入標的" }).click();
  await page.getByRole("button", { name: "加入 2330" }).click();
  for (const symbol of ["2317", "2303"]) {
    await page.getByRole("textbox", { name: "要加入的標的" }).fill(symbol);
    await page.keyboard.press("Enter");
  }
  await expect(rows).toHaveCount(3);
  await page.keyboard.press("Escape");
  await switchTo(page, "2303", "2303");
  // 2303 拖到 2317 前面，再用鍵盤把 2330 往下移一格
  await row("2303").dragTo(row("2317"), { targetPosition: { x: 40, y: 6 } });
  await expect(rows.nth(1)).toContainText("2303");
  await row("2330").getByRole("button").first().focus();
  await page.keyboard.press("Alt+ArrowDown");
  await expect(rows.nth(0)).toContainText("2303");
  await row("2317").hover();
  await page.getByRole("button", { name: "移除 2317" }).click();
  await expect.poll(() => [...mock.watchlists.values()].map((w) => w.symbols)).toEqual([["2303", "2330"]]);

  await page.reload();
  await waitForChart(page, "2303");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("2303");
  await rows.nth(1).getByRole("button").first().click();
  await waitForChart(page, "2330");

  await page.getByRole("button", { name: "清單選單" }).click();
  await page.getByRole("menuitem", { name: "新增清單" }).click();
  await page.getByRole("textbox", { name: "清單名稱" }).fill("觀察");
  await page.getByRole("button", { name: "確定" }).click();
  await expect(page.getByText("尚無自選股")).toBeVisible();
  await page.getByRole("button", { name: "清單選單" }).click();
  await page.getByRole("menuitem", { name: "刪除清單" }).click();
  await page.getByRole("button", { name: "確認刪除「觀察」" }).click();
  await expect(rows).toHaveCount(2);
  await expect.poll(() => mock.watchlists.size).toBe(1);
  expect(mock.pageErrors).toEqual([]);
});

test("情境 6：版面新增、切換、改名、刪除", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const select = page.getByRole("combobox", { name: "版面" });
  await expect.poll(() => mock.layouts.size).toBe(1);
  await openLayouts(page);
  await expect(page.getByRole("button", { name: "刪除版面" })).toBeDisabled();

  await page.getByRole("button", { name: "新增版面" }).click();
  await page.getByRole("textbox", { name: "版面名稱" }).fill("週線");
  await page.getByRole("button", { name: "確定" }).click();
  await page.getByRole("button", { name: "週", exact: true }).click();
  await openLayouts(page);
  await expect.poll(() => [...mock.layouts.values()].map((l) => `${l.name}:${l.interval}`)).toEqual(["預設:1d", "週線:1w"]);

  await select.selectOption({ label: "預設" });
  await expect(area(page)).toHaveAttribute("data-interval", "1d");
  await select.selectOption({ label: "週線" });
  await expect(area(page)).toHaveAttribute("data-interval", "1w");
  await page.reload();
  await waitForChart(page, "2330");
  await expect(area(page)).toHaveAttribute("data-interval", "1w");

  await openLayouts(page);
  await page.getByRole("group", { name: "版面" }).getByRole("button", { name: "改名" }).click();
  await page.getByRole("textbox", { name: "版面名稱" }).fill("長線");
  await page.getByRole("button", { name: "確定" }).click();
  await expect.poll(() => [...mock.layouts.values()].map((l) => l.name)).toEqual(["預設", "長線"]);

  await page.getByRole("button", { name: "刪除版面" }).click();
  await page.getByRole("button", { name: "確認刪除「長線」" }).click();
  await expect(area(page)).toHaveAttribute("data-interval", "1d");
  await expect.poll(() => [...mock.layouts.values()].map((l) => l.name)).toEqual(["預設"]);
  expect(mock.pageErrors).toEqual([]);
});

test("別的分頁改過版面：合併後通知，不整份覆蓋", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await expect.poll(() => mock.layouts.size).toBe(1);
  const [id, layout] = [...mock.layouts][0] as [string, NonNullable<ReturnType<typeof mock.layouts.get>>];
  mock.layouts.set(id, { ...layout, adjust: "forward", updated_at: "2027-01-01T00:00:00Z" });
  await page.getByRole("button", { name: "週", exact: true }).click();
  await expect(page.getByRole("contentinfo")).toContainText("在其他分頁改過，已併入");
  await expect(area(page)).toHaveAttribute("data-adjust", "forward");
  expect(mock.layouts.get(id)).toMatchObject({ interval: "1w", adjust: "forward" });
});

test("鍵盤：/ 聚焦搜尋、Esc 取消繪圖、Delete 刪除選取線條，輸入框中不觸發", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const search = page.getByRole("combobox", { name: "搜尋代碼或名稱" });
  await page.keyboard.press("/");
  await expect(search).toBeFocused();
  await expect(search).toHaveValue("");
  await page.keyboard.type("聯");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await waitForChart(page, "2454").catch(() => {});
  await expect(area(page)).toHaveAttribute("data-status", "error");
  await expect(page.getByRole("alert")).toContainText("查無 2454 的資料");
  await switchTo(page, "2330", "2330");

  const tool = page.getByRole("button", { name: "趨勢線", exact: true });
  await tool.click();
  await expect(tool).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(tool).toHaveAttribute("aria-pressed", "false");

  await drawTrendLine(page);
  await expect(drawingMain(page)).toHaveAttribute("aria-pressed", "true");
  await search.focus();
  await page.keyboard.press("Delete");
  await expect(drawingRows(page)).toHaveCount(1);
  await search.blur();
  await page.keyboard.press("Delete");
  await expect(drawingRows(page)).toHaveCount(0);
  await expect.poll(() => mock.drawings.get("2330")?.items.length).toBe(0);
  // 只有查無資料那一次的 404
  expect(mock.pageErrors.filter((m) => !m.includes("404"))).toEqual([]);
});

test("部位規劃：標明未含成本，另列依成本表的估算", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await page.getByRole("button", { name: "多單規劃", exact: true }).click();
  await clickAt(page, 0.6, 0.5); // 點一下就放好，停利停損帶預設值
  await styleBar(page).getByRole("button", { name: "設定" }).click();
  const position = page.getByLabel("部位試算");
  await expect(position).toContainText("未含成本");
  await expect(position).toContainText("含手續費、證交稅（估算）");
  await expect(position).toContainText("手續費 0.1425%");
  await page.getByRole("spinbutton", { name: "張數" }).fill("3");
  await page.getByRole("spinbutton", { name: "張數" }).press("Tab");
  await expect.poll(() => mock.drawings.get("2330")?.items[0]?.params?.qty_lots).toBe(3);
  expect(mock.pageErrors).toEqual([]);
});
