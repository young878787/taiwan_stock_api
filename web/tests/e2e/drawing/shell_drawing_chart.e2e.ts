/**
 * 繪圖操作介面中需要圖表側（A1）的行為。合併後放到 web/tests/e2e/shell/shell_drawing_chart.e2e.ts。
 */
import { expect, test, type Page } from "@playwright/test";

import { clickAt, drawingMain, drawingRows, drawTrendLine, mockShell, openShell, openTab, styleBar, toolRail, type ShellMock } from "../shell/shell_mock";

const items = (mock: ShellMock) => mock.drawings.get("2330")?.items ?? [];
const settings = (page: Page) => page.getByRole("dialog", { name: /設定$/ });

async function chartPoint(page: Page, fx: number, fy: number): Promise<[number, number]> {
  const box = await page.locator(".chart-area .chart").boundingBox();
  if (!box) throw new Error("找不到圖表容器");
  return [box.x + box.width * fx, box.y + box.height * fy];
}

test("再製、複製貼上：新增一條並選取，可復原", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await drawTrendLine(page);
  await styleBar(page).getByRole("button", { name: "再製" }).click();
  await expect(drawingRows(page)).toHaveCount(2);
  await expect(drawingMain(page).first()).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Control+c");
  await page.keyboard.press("Control+v");
  await expect.poll(() => items(mock).length).toBe(3);
  expect(new Set(items(mock).map((item) => item.id)).size).toBe(3);
  await page.keyboard.press("Control+z");
  await expect(drawingRows(page)).toHaveCount(2);
  expect(mock.pageErrors).toEqual([]);
});

test("雙擊線條開啟設定；雙擊文字直接改字", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await drawTrendLine(page, 0.4);
  await page.keyboard.press("Escape");
  await page.waitForTimeout(600); // 圖表剛畫完的短時間內不認雙擊，避免把收尾的點擊當成開設定
  await page.mouse.dblclick(...(await chartPoint(page, 0.675, 0.475)));
  await expect(settings(page)).toHaveAccessibleName("趨勢線設定");
  await settings(page).getByRole("button", { name: "關閉設定" }).click();

  await toolRail(page).getByRole("button", { name: "文字", exact: true }).click();
  await clickAt(page, 0.4, 0.75);
  await page.keyboard.type("支撐");
  await page.keyboard.press("Escape");
  await expect.poll(() => items(mock)[1]?.text).toBe("支撐");
  await page.keyboard.press("Escape");
  await expect(styleBar(page)).toHaveCount(0);
  await page.waitForTimeout(600);
  const [x, y] = await chartPoint(page, 0.4, 0.75);
  await page.mouse.dblclick(x + 14, y);
  await expect(page.getByRole("textbox", { name: "文字內容" })).toHaveValue("支撐");
  expect(mock.pageErrors).toEqual([]);
});

test("線條的右鍵選單：圖層、鎖定、刪除", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await drawTrendLine(page, 0.3);
  await drawTrendLine(page, 0.5);
  await expect.poll(() => items(mock).length).toBe(2);
  const first = items(mock)[0]?.id;
  const on = await chartPoint(page, 0.675, 0.375);
  const menu = page.getByRole("menu", { name: "趨勢線選單" });

  await page.mouse.click(...on, { button: "right" });
  await menu.getByRole("menuitem", { name: "移到最上層" }).click();
  await expect(menu).toHaveCount(0);
  await expect.poll(() => items(mock).find((item) => item.id === first)?.z).toBeGreaterThan(0);

  await page.mouse.click(...on, { button: "right" });
  await menu.getByRole("menuitem", { name: "鎖定" }).click();
  await expect(styleBar(page).getByRole("button", { name: "鎖定" })).toHaveAttribute("aria-pressed", "true");

  await page.mouse.click(...on, { button: "right" });
  await menu.getByRole("menuitem", { name: "刪除" }).click();
  await expect(drawingRows(page)).toHaveCount(1);
  expect(mock.pageErrors).toEqual([]);
});

test("空白處的右鍵選單：畫水平線、新增指標、Esc 與點外面關閉", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const menu = page.getByRole("menu", { name: "圖表選單" });
  const at = await chartPoint(page, 0.5, 0.6);
  await page.mouse.click(...at, { button: "right" });
  const draw = menu.getByRole("menuitem", { name: /畫水平線$/ });
  const price = Number(/在 ([\d.]+) 畫/.exec((await draw.textContent()) ?? "")?.[1]);
  await draw.click();
  await expect.poll(() => items(mock)[0]).toMatchObject({ tool: "horizontal_line", points: [{ price_raw: price }] });
  await expect(styleBar(page)).toBeVisible();

  const empty = await chartPoint(page, 0.5, 0.75);
  await page.mouse.click(...empty, { button: "right" });
  await expect(menu).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await page.mouse.click(...empty, { button: "right" });
  await page.getByRole("tab", { name: "物件" }).click();
  await expect(menu).toHaveCount(0);
  await page.mouse.click(...empty, { button: "right" });
  await menu.getByRole("menuitem", { name: "新增指標…" }).click();
  await expect(page.getByRole("dialog", { name: "新增指標" })).toBeVisible();
  expect(mock.pageErrors).toEqual([]);
});

test("連續繪圖：畫完不離開工具，Esc 才結束", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  const rail = toolRail(page);
  await rail.getByRole("button", { name: "連續繪圖" }).click();
  await rail.getByRole("button", { name: "趨勢線", exact: true }).click();
  for (const y of [0.3, 0.5]) {
    await clickAt(page, 0.5, y);
    await clickAt(page, 0.7, y + 0.1);
  }
  await expect.poll(() => items(mock).length).toBe(2);
  await expect(rail.getByRole("button", { name: "趨勢線", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(rail.getByRole("button", { name: "游標" })).toHaveAttribute("aria-pressed", "true");
  expect(mock.pageErrors).toEqual([]);
});

test("全部隱藏時點不到線條；全部鎖定時拖不動；兩者都不改存檔", async ({ page }) => {
  const mock = await mockShell(page);
  await openShell(page);
  await drawTrendLine(page, 0.4);
  await expect.poll(() => items(mock).length).toBe(1);
  await page.keyboard.press("Escape");
  const saved = structuredClone(items(mock));
  const on = await chartPoint(page, 0.675, 0.475);

  await page.keyboard.press("Control+Alt+h");
  await expect(toolRail(page).getByRole("button", { name: "全部隱藏" })).toHaveAttribute("aria-pressed", "true");
  await page.mouse.click(...on);
  await expect(styleBar(page)).toHaveCount(0);
  await page.keyboard.press("Control+Alt+h");
  await page.mouse.click(...on);
  await expect(styleBar(page)).toBeVisible();

  await toolRail(page).getByRole("button", { name: "全部鎖定" }).click();
  await page.mouse.move(...on);
  await page.mouse.down();
  await page.mouse.move(on[0], on[1] + 60, { steps: 6 });
  await page.mouse.up();
  await openTab(page, "物件");
  expect(items(mock)).toEqual(saved);
  expect(mock.pageErrors).toEqual([]);
});

/** 每種工具的點擊位置（部位點一下就放好）。 */
const PLACE: [group: string, tool: string, name: string, points: [number, number][]][] = [
  ["線條", "水平射線", "horizontal_ray", [[0.5, 0.5]]],
  ["線條", "垂直線", "vertical_line", [[0.5, 0.5]]],
  ["線條", "十字線", "cross_line", [[0.5, 0.5]]],
  ["線條", "箭頭", "arrow", [[0.4, 0.5], [0.6, 0.4]]],
  ["圖形", "橢圓", "ellipse", [[0.4, 0.5], [0.6, 0.4]]],
  ["圖形", "三角形", "triangle", [[0.4, 0.5], [0.6, 0.5], [0.5, 0.3]]],
  ["通道與費波", "費波擴展", "fib_extension", [[0.4, 0.6], [0.5, 0.4], [0.6, 0.5]]],
  ["通道與費波", "費波通道", "fib_channel", [[0.4, 0.6], [0.6, 0.4], [0.5, 0.65]]],
  ["部位與量測", "空單規劃", "short_position", [[0.5, 0.5]]],
  ["部位與量測", "量尺", "measure", [[0.4, 0.5], [0.6, 0.4]]],
  ["部位與量測", "漲跌停價線", "limit_price", [[0.5, 0.5]]],
  ["文字與標註", "標註框", "callout", [[0.4, 0.5], [0.6, 0.4]]],
  ["文字與標註", "價格標籤", "price_label", [[0.5, 0.5]]],
];

for (const [group, tool, name, points] of PLACE) {
  test(`由選單畫「${tool}」：存檔、出現樣式列、設定面板打得開`, async ({ page }) => {
    const mock = await mockShell(page);
    await openShell(page);
    await toolRail(page).getByRole("button", { name: `${group}…` }).click();
    await page.getByRole("menuitemradio", { name: tool, exact: true }).click();
    for (const [x, y] of points) await clickAt(page, x, y);
    await expect.poll(() => items(mock).map((item) => item.tool)).toEqual([name]);
    await expect(styleBar(page)).toBeVisible();
    if ((await settings(page).count()) === 0) await styleBar(page).getByRole("button", { name: "設定" }).click();
    await expect(settings(page)).toBeVisible();
    expect(mock.pageErrors).toEqual([]);
  });
}

test("圖上畫的字與量到的字寬相同：標籤底框包得住文字", async ({ page }) => {
  await mockShell(page);
  await openShell(page);
  const widths = await page.evaluate(() => {
    const measure = (canvas: HTMLCanvasElement) => {
      const context = canvas.getContext("2d") as CanvasRenderingContext2D;
      context.save();
      context.font = '12px "Inter Variable"';
      const { width } = context.measureText("1,111,111.11");
      context.restore();
      return width;
    };
    return { drawn: [...document.querySelectorAll("canvas")].map(measure), ruler: measure(document.createElement("canvas")) };
  });
  expect(widths.drawn.length).toBeGreaterThan(0);
  for (const width of widths.drawn) expect(width).toBeCloseTo(widths.ruler, 3);
});
