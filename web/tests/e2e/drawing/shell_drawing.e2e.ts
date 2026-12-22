/** 繪圖操作介面（計畫書 §1.3）：工具列、收藏列、樣式列、設定面板、物件清單、快捷鍵。 */
import { expect, test, type Page } from "@playwright/test";

import { clickAt, drawingMain, drawingRows, drawTrendLine, mockShell, openShell, openTab, pickDash, styleBar, toolRail, type ShellMock } from "../shell/shell_mock";

const items = (mock: ShellMock) => mock.drawings.get("2330")?.items ?? [];
const favorites = (page: Page) => page.getByRole("toolbar", { name: "收藏工具" });
const settings = (page: Page) => page.getByRole("dialog", { name: /設定$/ });
const boxOf = async (page: Page, testId: string) => {
  const box = await page.getByTestId(testId).boundingBox();
  if (!box) throw new Error(`找不到 ${testId}`);
  return box;
};

async function pickTool(page: Page, group: string, tool: string): Promise<void> {
  await toolRail(page).getByRole("button", { name: `${group}…` }).click();
  await page.getByRole("menuitemradio", { name: tool, exact: true }).click();
}

test("工具選單：分段、方向鍵操作、記住每組上次的工具", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const rail = toolRail(page);
  await expect(rail.getByRole("button", { name: "游標" })).toHaveAttribute("aria-pressed", "true");

  await rail.getByRole("button", { name: "線條…" }).focus();
  await page.keyboard.press("Enter");
  const menu = page.getByRole("menu", { name: "線條…" });
  await expect(menu.getByRole("group")).toHaveCount(2);
  await expect(menu.getByRole("menuitemradio", { name: "趨勢線" })).toBeFocused();
  await page.keyboard.press("ArrowDown"); // 收藏星號
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitemradio", { name: "射線", exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(menu).toHaveCount(0);
  await expect(rail.getByRole("button", { name: "射線", exact: true })).toHaveAttribute("aria-pressed", "true");
  await rail.getByRole("button", { name: "游標" }).click();
  await expect(rail.getByRole("button", { name: "射線", exact: true })).toHaveAttribute("aria-pressed", "false");

  await page.reload();
  await expect(rail.getByRole("button", { name: "射線", exact: true })).toBeEnabled();
  expect(mock.pageErrors).toEqual([]);
});

test("收藏列：加星號出現、可拖動且不超出圖表區、重整後還在、可關閉再打開", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await toolRail(page).getByRole("button", { name: "線條…" }).click();
  await page.getByRole("menuitemcheckbox", { name: "收藏 趨勢線" }).click();
  await page.getByRole("menuitemradio", { name: "水平線" }).hover();
  await page.getByRole("menuitemcheckbox", { name: "收藏 水平線" }).click();
  await page.keyboard.press("Escape");
  await expect(favorites(page).getByRole("button", { name: /線$/ })).toHaveCount(2);

  const grip = await favorites(page).getByRole("button", { name: "移動收藏列" }).boundingBox();
  if (!grip) throw new Error("找不到把手");
  await page.mouse.move(grip.x + 8, grip.y + 8);
  await page.mouse.down();
  await page.mouse.move(5, 2000, { steps: 5 });
  await page.mouse.up();
  const area = await boxOf(page, "chart-area");
  const inside = async () => {
    const bar = await favorites(page).boundingBox();
    return bar && [Math.round(bar.x - area.x), Math.round(area.y + area.height - bar.y - bar.height)];
  };
  expect(await inside()).toEqual([8, 8]);

  await page.reload();
  await expect(favorites(page)).toBeVisible();
  expect(await inside()).toEqual([8, 8]);
  await favorites(page).getByRole("button", { name: "水平線" }).click();
  await clickAt(page, 0.5, 0.4);
  await expect.poll(() => items(mock).map((item) => item.tool)).toEqual(["horizontal_line"]);

  await favorites(page).getByRole("button", { name: "關閉收藏列" }).click();
  await expect(favorites(page)).toHaveCount(0);
  await toolRail(page).getByRole("button", { name: "收藏列" }).click();
  await expect(favorites(page)).toBeVisible();
  expect(mock.pageErrors).toEqual([]);
});

test("樣式列：依工具顯示、即時存檔、新線沿用、重設", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await expect(styleBar(page)).toHaveCount(0);
  await drawTrendLine(page);
  const bar = styleBar(page);
  await expect(bar.getByRole("button", { name: "填色" })).toHaveCount(0);
  await bar.getByRole("button", { name: "顏色" }).click();
  await page.getByRole("button", { name: "紅", exact: true }).click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("group", { name: "顏色" })).toHaveCount(0);
  await bar.getByRole("button", { name: /^粗細/ }).click();
  await page.getByRole("menuitemradio", { name: "3px" }).click();
  await pickDash(page, "虛線");
  const style = { color: "#cf3844", width: 3, dash: "dashed" };
  await expect.poll(() => items(mock)[0]?.style).toEqual(style);

  await drawTrendLine(page, 0.5);
  await expect.poll(() => items(mock).map((item) => item.style)).toEqual([style, style]);
  await bar.getByRole("button", { name: "設定" }).click();
  await settings(page).getByRole("button", { name: "重設樣式" }).click();
  await expect.poll(() => items(mock)[1]?.style).toBeUndefined();

  await pickTool(page, "圖形", "矩形");
  await clickAt(page, 0.3, 0.5);
  await clickAt(page, 0.45, 0.6);
  await bar.getByRole("button", { name: "填色" }).click();
  await page.getByRole("button", { name: "綠", exact: true }).click();
  await page.getByRole("slider", { name: "不透明度" }).fill("40");
  await expect.poll(() => items(mock)[2]?.style).toEqual({ fill: "#157f5f66" });
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(bar).toHaveCount(0);
  expect(mock.pageErrors).toEqual([]);
});

test("設定面板：座標、費波比例、文字放好就能輸入", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await drawTrendLine(page);
  await styleBar(page).getByRole("button", { name: "設定" }).click();
  await settings(page).getByRole("button", { name: "座標" }).click();
  await settings(page).getByLabel("點 1價格").fill("55.5");
  await settings(page).getByLabel("點 1日期").fill("2008-03-09"); // 星期日
  await settings(page).getByLabel("點 1日期").press("Tab");
  await expect.poll(() => items(mock)[0]?.points[0]).toEqual({ time: "2008-03-07", price_raw: 55.5 });
  await expect(settings(page).getByLabel("點 1日期")).toHaveValue("2008-03-07");
  await settings(page).getByRole("button", { name: "關閉設定" }).click();

  await pickTool(page, "通道與費波", "費波回撤");
  await clickAt(page, 0.3, 0.3);
  await clickAt(page, 0.5, 0.6);
  await styleBar(page).getByRole("button", { name: "設定" }).click();
  await settings(page).getByRole("button", { name: "比例" }).click();
  await settings(page).getByRole("button", { name: "移除比例 0.236" }).click();
  await settings(page).getByRole("button", { name: "新增比例" }).click();
  await expect.poll(() => items(mock)[1]?.params?.levels).toEqual([0, 0.382, 0.5, 0.618, 0.786, 1, 1.1]);

  await toolRail(page).getByRole("button", { name: "文字", exact: true }).click();
  await clickAt(page, 0.4, 0.75);
  await expect(page.getByRole("textbox", { name: "文字內容" })).toBeFocused();
  await page.keyboard.type("突破前高");
  await page.keyboard.press("Enter");
  await page.keyboard.type("量增");
  await page.keyboard.press("Escape");
  await expect(settings(page)).toHaveCount(0);
  await expect.poll(() => items(mock)[2]?.text).toBe("突破前高\n量增");
  expect(mock.pageErrors).toEqual([]);
});

test("物件清單：選取、隱藏、鎖定、拖曳換圖層、全部刪除後一次復原", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openTab(page, "物件");
  await expect(page.getByText("這檔還沒有線條")).toBeVisible();
  for (const y of [0.2, 0.35, 0.5]) await drawTrendLine(page, y);
  await expect(drawingRows(page)).toHaveCount(3);
  await expect.poll(() => items(mock).length).toBe(3);
  const [a, b, c] = items(mock).map((item) => item.points[0]?.time + " " + Math.round((item.points[0]?.price_raw ?? 0) * 100) / 100) as [string, string, string];
  await expect(drawingMain(page)).toContainText([c, b, a]);

  await drawingRows(page).nth(2).dragTo(drawingRows(page).nth(0));
  await expect(drawingMain(page)).toContainText([a, c, b]);
  await expect.poll(() => items(mock).filter((item) => item.z !== undefined).length).toBe(1);

  await drawingRows(page).nth(1).hover();
  await drawingRows(page).nth(1).getByRole("button", { name: "鎖定 趨勢線" }).click();
  await drawingRows(page).nth(1).getByRole("button", { name: "隱藏 趨勢線" }).click();
  await expect.poll(() => items(mock)[2]).toMatchObject({ locked: true, visible: false });
  await drawingRows(page).nth(1).getByRole("button", { name: "刪除 趨勢線" }).click();
  await expect(drawingRows(page)).toHaveCount(2);

  await page.getByRole("button", { name: "刪除全部", exact: true }).click();
  await expect(drawingRows(page)).toHaveCount(2);
  await page.getByRole("button", { name: "刪除全部", exact: true }).click();
  await expect(drawingRows(page)).toHaveCount(0);
  await page.keyboard.press("Control+z");
  await expect(drawingRows(page)).toHaveCount(2);
  expect(mock.pageErrors).toEqual([]);
});

test("快捷鍵：Alt 選工具、? 開說明；輸入框中不觸發", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const rail = toolRail(page);
  await page.keyboard.press("Alt+t");
  await expect(rail.getByRole("button", { name: "趨勢線", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Alt+h");
  await expect(rail.getByRole("button", { name: "水平線", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");

  const search = page.getByRole("combobox", { name: "搜尋代碼或名稱" });
  await search.focus();
  await page.keyboard.press("Alt+t");
  await page.keyboard.type("?");
  await expect(rail.getByRole("button", { name: "游標" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await search.fill("");
  await search.blur();

  await page.keyboard.press("?");
  const help = page.getByRole("dialog", { name: "快捷鍵" });
  await expect(help).toContainText("費波回撤");
  await page.keyboard.press("Escape");
  await expect(help).toHaveCount(0);
  expect(mock.pageErrors).toEqual([]);
});

test("縮成窄螢幕：只看不畫，浮動列不顯示、快捷鍵不進入繪圖", async ({ page }) => {
  await mockShell(page);
  await openShell(page);
  await drawTrendLine(page);
  await expect(styleBar(page)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(styleBar(page)).toBeHidden();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Alt+t");
  await page.setViewportSize({ width: 1280, height: 720 });
  await expect(toolRail(page).getByRole("button", { name: "游標" })).toHaveAttribute("aria-pressed", "true");
});
