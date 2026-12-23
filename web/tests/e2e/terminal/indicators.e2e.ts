/** 指標：新增對話框（搜尋、收藏、樣版）、設定對話框（預覽、取消還原、樣式）、側欄總覽。 */
import { expect, test, type Page } from "@playwright/test";

import { mockShell, openShell, openTab, type ShellMock } from "../shell/shell_mock";

const addDialog = (page: Page) => page.getByRole("dialog", { name: "新增指標" });
const settings = (page: Page, name = "簡單移動平均") => page.getByRole("dialog", { name });
const legend = (page: Page) => page.getByLabel("最新行情");
const applied = (page: Page) => page.getByRole("list", { name: "已套用指標" }).getByRole("listitem");
const rows = (page: Page) => addDialog(page).getByRole("list", { name: "可加入的指標" });
const layoutOf = (mock: ShellMock) => [...mock.layouts.values()][0];
const ids = (mock: ShellMock) => layoutOf(mock)?.indicators.map((i) => i.id);
const puts = (mock: ShellMock) => mock.calls.filter((call) => call === "PUT layouts").length;

async function openAdd(page: Page): Promise<void> {
  await openTab(page, "指標");
  await page.getByRole("button", { name: "新增指標" }).click();
  await expect(addDialog(page)).toBeVisible();
}
async function openSettings(page: Page, name: string): Promise<void> {
  await openTab(page, "指標");
  await page.getByRole("list", { name: "已套用指標" }).getByRole("button", { name: `設定 ${name}`, exact: true }).click();
}
/** 圖上某個顏色的像素數；反鋸齒的淡色不算。 */
const pixels = (page: Page, rgb: [number, number, number]) =>
  page.evaluate(([r, g, b]) => {
    let count = 0;
    for (const canvas of document.querySelectorAll<HTMLCanvasElement>(".chart-area canvas")) {
      if (canvas.width === 0 || canvas.height === 0) continue;
      const data = canvas.getContext("2d")?.getImageData(0, 0, canvas.width, canvas.height).data ?? [];
      for (let i = 0; i < data.length; i += 4) {
        if (Math.abs((data[i] ?? 0) - r) < 24 && Math.abs((data[i + 1] ?? 0) - g) < 24 && Math.abs((data[i + 2] ?? 0) - b) < 24 && (data[i + 3] ?? 0) > 200) count++;
      }
    }
    return count;
  }, rgb);

test("搜尋、鍵盤加入、連續加入", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openAdd(page);
  const search = page.getByRole("searchbox", { name: "搜尋指標" });
  await expect(search).toBeFocused();
  for (const query of ["布林", "boll", "BOLL"]) {
    await search.fill(query);
    await expect(rows(page).getByRole("listitem").first()).toContainText("布林通道");
  }
  await search.fill("KDJ");
  await expect(rows(page).getByRole("listitem")).toHaveCount(1);
  await expect(rows(page)).toContainText("KD 隨機指標");
  await search.fill("均線");
  await expect(rows(page).getByRole("listitem")).toHaveCount(3);

  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(rows(page).getByRole("listitem").nth(1)).toContainText("已加入");
  await expect(addDialog(page).getByRole("status")).toHaveText("已加入 指數移動平均");
  await expect(addDialog(page)).toBeVisible();
  // 在列上直接打字回到搜尋框
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(search).toBeFocused();
  await search.fill("rsi");
  await page.keyboard.press("Enter");
  await expect.poll(() => ids(mock)).toEqual(["sma", "vol_ma", "ema", "rsi"]);

  await search.fill("不存在的東西");
  await expect(addDialog(page)).toContainText("找不到「不存在的東西」");
  await page.keyboard.press("Escape");
  await expect(addDialog(page)).toHaveCount(0);
  await expect(applied(page)).toHaveCount(4);
  expect(mock.pageErrors).toEqual([]);
});

test("分類、籌碼與收藏；收藏在重整後還在", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openAdd(page);
  const category = (name: string) => addDialog(page).getByRole("navigation", { name: "分類" }).getByRole("button", { name });
  await expect(category("趨勢")).toHaveAttribute("aria-pressed", "true");
  await category("籌碼").click();
  await rows(page).getByRole("button", { name: /^三大法人/ }).click();
  await expect.poll(() => layoutOf(mock)?.chips).toEqual([{ kind: "institutional", series: "total" }]);
  await expect(rows(page).getByRole("button", { name: /^三大法人/ })).toBeDisabled();
  await category("動能").click();
  await rows(page).getByRole("button", { name: "收藏 乖離率" }).click();

  await page.reload();
  await expect(legend(page)).toContainText("SMA 20");
  await openAdd(page);
  await expect(category("收藏")).toHaveAttribute("aria-pressed", "true");
  await expect(rows(page).getByRole("listitem")).toHaveCount(1);
  await expect(rows(page)).toContainText("乖離率");
  await expect(addDialog(page)).toContainText("收藏存在這台裝置");
  await rows(page).getByRole("button", { name: "取消收藏 乖離率" }).click();
  await expect(rows(page).getByRole("listitem")).toHaveCount(0);
  expect(mock.pageErrors).toEqual([]);
});

test("滿 20 個停用所有指標列", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openAdd(page);
  await page.getByRole("searchbox").fill("kdj");
  for (let i = 0; i < 18; i++) await rows(page).getByRole("button", { name: /^KD/ }).click();
  await expect(rows(page).getByRole("button", { name: /^KD/ })).toBeDisabled();
  await expect(addDialog(page)).toContainText("最多 20 個指標");
  await expect(page.getByRole("searchbox")).toBeFocused();
  await expect.poll(() => ids(mock)?.length).toBe(20);
  // 已滿時按 Enter 不會按到後面的樣版
  await page.getByRole("searchbox").fill("均線");
  await page.keyboard.press("Enter");
  await expect(addDialog(page)).not.toContainText("已套用");
  expect(mock.pageErrors).toEqual([]);
});

test("設定：預覽不存檔，取消、Esc、點外面都還原，確定只存一次", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await expect.poll(() => puts(mock)).toBeGreaterThan(0);
  const value = legend(page).locator(".legend-row", { hasText: "SMA" }).locator(":scope > span").first();
  // 合成資料固定，直接比數值：圖上重算完成前會短暫顯示「—」
  await expect(value).toHaveText("58.92");
  const before = puts(mock);

  const closings: [string, () => Promise<void>][] = [
    ["取消", () => settings(page).getByRole("button", { name: "取消" }).click()],
    ["Esc", () => page.keyboard.press("Escape")],
    ["點外面", () => page.mouse.click(500, 400)],
    ["關閉", () => settings(page).getByRole("button", { name: "關閉" }).click()],
  ];
  for (const [how, close] of closings) {
    await openSettings(page, "SMA 20");
    const days = settings(page).getByRole("spinbutton", { name: "天數" });
    await expect(days).toBeFocused();
    await days.fill("5");
    await expect(legend(page), how).toContainText("SMA 5");
    await expect(value, how).toHaveText("60.84");
    await close();
    await expect(settings(page), how).toHaveCount(0);
    await expect(legend(page), how).toContainText("SMA 20");
    await expect(value, how).toHaveText("58.92");
  }
  // 存檔有 300ms 的合併時間：等過了仍沒有寫入
  await page.waitForTimeout(600);
  expect(puts(mock)).toBe(before);

  await openSettings(page, "SMA 20");
  await settings(page).getByRole("spinbutton", { name: "天數" }).fill("3");
  await settings(page).getByRole("spinbutton", { name: "天數" }).fill("34");
  await page.waitForTimeout(600);
  expect(puts(mock)).toBe(before);
  await page.keyboard.press("Enter");
  await expect(settings(page)).toHaveCount(0);
  await expect.poll(() => layoutOf(mock)?.indicators[0]?.params).toEqual({ n: 34, source: "close" });
  await page.waitForTimeout(600);
  expect(puts(mock)).toBe(before + 1);
  await expect(legend(page)).toContainText("SMA 34");

  // 沒有改動就按確定：不寫入
  await openSettings(page, "SMA 34");
  await settings(page).getByRole("button", { name: "確定" }).click();
  await page.waitForTimeout(600);
  expect(puts(mock)).toBe(before + 1);
  expect(mock.pageErrors).toEqual([]);
});

test("設定：不合法的參數顯示原因並停用確定；恢復預設", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openAdd(page);
  await page.getByRole("searchbox").fill("macd");
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await openSettings(page, "MACD 12, 26, 9");
  const dialog = settings(page, "MACD");
  const confirm = dialog.getByRole("button", { name: "確定" });
  await dialog.getByRole("spinbutton", { name: "快線" }).fill("0");
  await expect(dialog.getByRole("alert")).toHaveText("快線必須是 1～200 的整數");
  await expect(confirm).toBeDisabled();
  await dialog.getByRole("spinbutton", { name: "快線" }).fill("30");
  await expect(dialog.getByRole("alert")).toHaveText("快線必須小於慢線");
  await expect(confirm).toBeDisabled();
  await dialog.getByRole("button", { name: "恢復預設" }).click();
  await expect(dialog.getByRole("spinbutton", { name: "快線" })).toHaveValue("12");
  await dialog.getByRole("spinbutton", { name: "快線" }).press("ArrowUp");
  await expect(dialog.getByRole("spinbutton", { name: "快線" })).toHaveValue("13");
  await expect(dialog.getByText("依漲跌上色")).toBeVisible();
  await dialog.getByText("說明").click();
  await expect(dialog.locator(".ind-formula")).toContainText("EMA");
  await confirm.click();
  await expect.poll(() => layoutOf(mock)?.indicators.at(-1)?.params).toMatchObject({ fast: 13, slow: 26 });
  expect(mock.pageErrors).toEqual([]);
});

test("樣式：顏色、粗細、線型在圖上生效並存進版面", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openSettings(page, "SMA 20");
  const line = settings(page).getByRole("group", { name: "均線" });
  await line.getByRole("button", { name: /^顏色/ }).click();
  await line.getByRole("textbox", { name: "色碼" }).fill("#ff00ff");
  // Esc 先收浮層，對話框留著
  await page.keyboard.press("Escape");
  await expect(line.getByRole("textbox", { name: "色碼" })).toHaveCount(0);
  await expect(settings(page)).toBeVisible();
  const magenta = () => pixels(page, [255, 0, 255]);
  const pick = async (button: RegExp, option: string) => {
    await line.getByRole("button", { name: button }).click();
    await page.getByRole("menuitemradio", { name: option }).click();
  };
  await pick(/^粗細/, "2px");
  await expect.poll(magenta).toBeGreaterThan(300);
  const thin = await magenta();
  await pick(/^粗細/, "4px");
  await expect.poll(magenta).toBeGreaterThan(thin * 1.5);
  const solid = await magenta();
  await pick(/^線型/, "點線");
  await expect.poll(magenta).toBeLessThan(solid * 0.8);
  await settings(page).getByRole("button", { name: "確定" }).click();
  await expect.poll(() => layoutOf(mock)?.indicators[0]).toMatchObject({ style: { value: "#ff00ff" }, line: { value: { width: 4, dash: "dotted" } } });

  await openSettings(page, "SMA 20");
  await settings(page).getByRole("button", { name: "恢復預設" }).click();
  await expect.poll(magenta).toBe(0);
  await settings(page).getByRole("button", { name: "取消" }).click();
  await expect.poll(magenta).toBeGreaterThan(300);
  expect(mock.pageErrors).toEqual([]);
});

test("樣版：套用後可還原；自訂樣版可存、覆蓋、刪除", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openAdd(page);
  const dialog = addDialog(page);
  await dialog.getByRole("button", { name: "樣版", exact: true }).click();
  await dialog.getByRole("button", { name: /^均線組/ }).click();
  await expect(dialog).toContainText("已套用「均線組」");
  await expect.poll(() => layoutOf(mock)?.indicators.map((i) => i.params.n ?? i.id)).toEqual([5, 10, 20, 60, 120, 240, "vol_ma"]);
  await dialog.getByRole("button", { name: "還原" }).click();
  await expect.poll(() => ids(mock)).toEqual(["sma", "vol_ma"]);
  await expect(dialog.getByRole("button", { name: "還原" })).toHaveCount(0);

  const name = dialog.getByRole("textbox", { name: "把目前的指標存成樣版" });
  const save = dialog.getByRole("button", { name: "儲存" });
  await name.fill("均線組");
  await expect(save).toBeDisabled();
  await name.fill("我的組合");
  await save.click();
  await expect(dialog.getByRole("button", { name: /^我的組合/ })).toContainText("SMA 20、均量 5, 20");
  await dialog.getByRole("button", { name: /^動能 SMA/ }).click();
  await name.fill("我的組合");
  await save.click();
  await expect(dialog).toContainText("已有「我的組合」，要覆蓋嗎？");
  await dialog.getByRole("button", { name: "覆蓋" }).click();
  await expect(dialog.getByRole("button", { name: /^我的組合/ })).toContainText("威廉 14");

  await page.reload();
  await expect(legend(page)).toContainText("SMA 20");
  await openAdd(page);
  await dialog.getByRole("button", { name: "樣版", exact: true }).click();
  await dialog.getByRole("button", { name: "刪除樣版 我的組合" }).click();
  await dialog.getByRole("button", { name: "刪除樣版 我的組合" }).click();
  await expect(dialog).toContainText("還沒有自訂樣版");
  expect(mock.pageErrors).toEqual([]);
});

test("側欄總覽：排序、顯示、移除、空狀態；對話框可拖動", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await openTab(page, "指標");
  await expect(applied(page)).toHaveCount(2);
  await expect(page.getByRole("tabpanel", { name: "指標" }).getByRole("spinbutton")).toHaveCount(0);
  await applied(page).nth(1).locator(".ind-item").press("Alt+ArrowUp");
  await expect.poll(() => ids(mock)).toEqual(["vol_ma", "sma"]);
  await applied(page).nth(1).dragTo(applied(page).nth(0));
  await expect.poll(() => ids(mock)).toEqual(["sma", "vol_ma"]);

  await openSettings(page, "SMA 20");
  const heading = settings(page).getByRole("heading", { name: "簡單移動平均" });
  const from = await heading.boundingBox();
  if (!from) throw new Error("找不到標題");
  await page.mouse.move(from.x + 5, from.y + 5);
  await page.mouse.down();
  await page.mouse.move(from.x - 395, from.y + 105, { steps: 4 });
  await page.mouse.up();
  const to = await heading.boundingBox();
  expect([Math.round((to?.x ?? 0) - from.x), Math.round((to?.y ?? 0) - from.y)]).toEqual([-400, 100]);
  await page.keyboard.press("Escape");

  await page.getByRole("list", { name: "已套用指標" }).getByRole("button", { name: "隱藏 SMA 20" }).click();
  await expect.poll(() => layoutOf(mock)?.indicators[0]?.visible).toBe(false);
  for (const name of ["SMA 20", "均量 5, 20"]) await page.getByRole("list", { name: "已套用指標" }).getByRole("button", { name: `移除 ${name}` }).click();
  await expect(page.getByRole("tabpanel", { name: "指標" })).toContainText("還沒有指標");
  await expect.poll(() => ids(mock)).toEqual([]);
  expect(mock.pageErrors).toEqual([]);
});
