/** 圖表導覽與副圖（第二期 W1，驗收清單 3～13、15～20）。數值在示範頁以 ChartPort 讀取，操作在殼層驗證。 */
import { expect, test, type Page } from "@playwright/test";

import type { Layout } from "../../../src/data";
import { bars, chartBox, mockApi, openChart, synthetic } from "../chart_mock";
import { area, clickAt, drawTrendLine, mockShell, openShell, type ShellMock } from "../shell/shell_mock";

const LAST = "2008-04-18";
const legendDate = (page: Page) => page.getByTestId("legend-date");
const latest = (page: Page) => page.getByRole("button", { name: "回到最新" });
const toggle = (page: Page, name: string) => page.getByRole("group", { name: "價格軸" }).getByRole("button", { name });
const scale = (page: Page, name: string) => page.getByRole("group", { name: "價格座標" }).getByRole("button", { name, exact: true });
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

const viewport = (page: Page) => page.evaluate(() => window.__demo.port.getViewport());
/** 價格軸的寬度會隨標籤長短差幾個像素（函式庫刻意延遲收窄），位置要相對於繪圖區右緣比。 */
const fromRight = (page: Page) =>
  page.evaluate(() => {
    const { port } = window.__demo;
    const view = port.getViewport();
    const width = (document.querySelector(".chart")?.clientWidth ?? 0) - (port.getViewState().plot?.right ?? 0);
    return { bar: view?.barWidth, to: view?.to, gap: width - (view?.lastBarX ?? 0) };
  });
const viewState = (page: Page) => page.evaluate(() => window.__demo.port.getViewState());
/** 函式庫在微任務排版、狀態在下一個影格更新。 */
const settle = (page: Page) => page.evaluate(() => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))));

async function openDemo(page: Page): Promise<void> {
  await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  await settle(page);
}

const MACD = { id: "macd", params: { fast: 12, slow: 26, signal: 9 } };
const RSI = { id: "rsi", params: { n: 14 } };
const layoutWith = (changes: Partial<Layout>): Layout => ({
  schema_version: 1,
  id: "11111111-1111-4111-8111-111111111111",
  name: "預設",
  interval: "1d",
  adjust: "none",
  indicators: [{ id: "sma", params: { n: 20 } }, { id: "vol_ma", params: { short: 5, long: 20 } }, MACD, RSI],
  updated_at: "2026-12-01T00:00:00Z",
  ...changes,
});

async function openWith(page: Page, changes: Partial<Layout> = {}): Promise<ShellMock> {
  const mock = await mockShell(page);
  const layout = layoutWith(changes);
  mock.layouts.set(layout.id, layout);
  await openShell(page);
  return mock;
}
const saved = (mock: ShellMock): Layout => [...mock.layouts.values()][0] as Layout;
/** 重新整理前等版面存到伺服器。 */
async function reload(page: Page, mock: ShellMock, stored: (layout: Layout) => boolean): Promise<void> {
  await expect.poll(() => stored(saved(mock))).toBe(true);
  await page.reload();
  await expect(area(page)).toHaveAttribute("data-status", "ready");
}

/** 副圖按鈕組的位置＝該副圖上緣（相對圖表區）。 */
async function paneTop(page: Page, name: string): Promise<number> {
  const group = await page.getByRole("group", { name: `${name} 副圖` }).boundingBox();
  const box = await area(page).boundingBox();
  if (!group || !box) throw new Error(`找不到 ${name} 副圖`);
  return group.y - box.y;
}
/** 副圖中間的空白處。 */
async function inPane(page: Page, name: string): Promise<{ x: number; y: number }> {
  const box = await area(page).boundingBox();
  if (!box) throw new Error("找不到圖表區");
  return { x: box.x + box.width * 0.4, y: box.y + (await paneTop(page, name)) + 50 };
}

test.describe("畫面平移與縮放（示範頁）", () => {
  test("平移、縮放、頭尾與重設的數值", async ({ page }) => {
    await openDemo(page);
    const [start, home] = [await viewport(page), await fromRight(page)];
    const call = async (run: () => void) => {
      await page.evaluate(run);
      await settle(page);
      return viewport(page);
    };
    const older = await call(() => window.__demo.port.scrollBars(-1));
    expect(older?.lastBarX).toBeCloseTo((start?.lastBarX ?? 0) + (start?.barWidth ?? 0), 0);
    expect(await call(() => window.__demo.port.scrollBars(1))).toEqual(start);

    // 右緣那根不動：先捲到歷史中間，右緣是一根看得到的 K 棒
    await call(() => window.__demo.port.scrollBars(-100));
    const before = await viewport(page);
    const zoomed = await call(() => [1, 2, 3].forEach(() => window.__demo.port.zoomBy(1.2)));
    expect(zoomed?.barWidth).toBeCloseTo((before?.barWidth ?? 0) * 1.2 ** 3, 5);
    expect(zoomed?.to).toBe(before?.to);
    const back = await call(() => [1, 2, 3].forEach(() => window.__demo.port.zoomBy(1 / 1.2)));
    expect(back?.barWidth).toBeCloseTo(before?.barWidth ?? 0, 5);
    expect(Math.abs((back?.lastBarX ?? 0) - (before?.lastBarX ?? 0))).toBeLessThanOrEqual(1);

    // 棒寬夾在上下限，不會因為超出而沒反應
    expect((await call(() => window.__demo.port.zoomBy(1000)))?.barWidth).toBeCloseTo(100, 3);
    expect((await call(() => window.__demo.port.zoomBy(0.0001)))?.barWidth).toBeCloseTo(1, 3);

    const series = await bars(page);
    expect((await call(() => window.__demo.port.scrollToEarliest()))?.from).toBe(series[0]?.date);
    expect((await viewState(page)).atLatest).toBe(true); // 1px 一根時整段都在畫面內
    await call(() => window.__demo.port.setAutoScale(true));
    await call(() => window.__demo.port.resetView());
    expect(await fromRight(page)).toEqual(home);
  });

  test("Shift＋滾輪平移、Ctrl＋滾輪以游標為中心縮放且不縮放頁面", async ({ page }) => {
    await openDemo(page);
    const box = await chartBox(page);
    await page.evaluate(() => window.__demo.port.scrollBars(-100));
    await page.mouse.move(box.x + 400, box.y + 200);
    const start = await viewport(page);
    await page.keyboard.down("Shift");
    await page.mouse.wheel(0, -200);
    await page.keyboard.up("Shift");
    await expect.poll(async () => (await viewport(page))?.lastBarX).toBeCloseTo((start?.lastBarX ?? 0) + 200, 0);
    expect((await viewport(page))?.barWidth).toBe(start?.barWidth);

    const dateAt = () => page.evaluate(() => window.__demo.crosshair?.bar.date);
    await page.mouse.move(box.x + 401, box.y + 200);
    const under = await dateAt();
    const prevented = page.evaluate(
      () => new Promise<boolean>((done) => window.addEventListener("wheel", (event) => done(event.defaultPrevented), { once: true })),
    );
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, -100);
    await page.keyboard.up("Control");
    expect(await prevented).toBe(true);
    await expect.poll(async () => (await viewport(page))?.barWidth).toBeGreaterThan(start?.barWidth ?? 0);
    await page.mouse.move(box.x + 402, box.y + 200);
    expect(await dateAt()).toBe(under);
  });

  test("拖價格軸後不再自動，雙擊或按自動恢復；時間軸雙擊回到預設寬度與最新", async ({ page }) => {
    await openDemo(page);
    const box = await chartBox(page);
    const start = await fromRight(page);
    expect((await viewState(page)).autoScale).toBe(true);
    const axis = { x: box.x + box.width - 15, y: box.y + 200 };
    const drag = async () => {
      await page.mouse.move(axis.x, axis.y);
      await page.mouse.down();
      await page.mouse.move(axis.x, axis.y + 80, { steps: 5 });
      await page.mouse.up();
      await settle(page);
      expect((await viewState(page)).autoScale).toBe(false);
    };
    await drag();
    await page.mouse.dblclick(axis.x, axis.y);
    await settle(page);
    expect((await viewState(page)).autoScale).toBe(true);
    await page.waitForTimeout(500); // 不和下一次按下連成雙擊
    await drag();
    await page.evaluate(() => window.__demo.port.setAutoScale(true));
    expect((await viewState(page)).autoScale).toBe(true);

    const below = { x: box.x + 300, y: box.y + box.height - 8 };
    await page.mouse.move(below.x, below.y);
    await page.mouse.down();
    await page.mouse.move(below.x + 150, below.y, { steps: 5 });
    await page.mouse.up();
    await settle(page);
    expect((await viewport(page))?.barWidth).not.toBe(start.bar);
    await page.waitForTimeout(500);
    await page.mouse.dblclick(below.x, below.y);
    await settle(page);
    expect(await fromRight(page)).toEqual(start);
  });

  test("跳到日期置中且棒寬不變；週 K 落在包含該日的那根；重播只到重播日", async ({ page }) => {
    await openDemo(page);
    const series = await bars(page);
    const start = await viewport(page);
    const go = async (date: string) => {
      const landed = await page.evaluate((d) => window.__demo.port.goToDate(d), date);
      await settle(page);
      return landed?.date;
    };
    // 2007-03-04 是星期日
    expect(await go("2007-03-04")).toBe("2007-03-02");
    const centered = await page.evaluate(() => {
      const { port, crosshair } = window.__demo;
      const view = port.getViewport();
      const all = port.getBars();
      const index = all.findIndex((b) => b.date === "2007-03-02");
      return { x: (view?.lastBarX ?? 0) - (all.length - 1 - index) * (view?.barWidth ?? 0), crosshair: crosshair?.bar.date, bar: view?.barWidth };
    });
    const { right } = (await viewState(page)).plot ?? { right: 0 };
    expect(Math.abs(centered.x - ((await chartBox(page)).width - right) / 2)).toBeLessThanOrEqual(2);
    expect(centered).toMatchObject({ crosshair: "2007-03-02", bar: start?.barWidth });
    expect(await go("1999-01-01")).toBe(series[0]?.date);
    expect(await go("2030-01-01")).toBe(LAST);

    await page.evaluate(() => window.__demo.port.setInterval("1w"));
    expect(await go("2007-03-06")).toBe("2007-03-09");
    await page.evaluate(() => window.__demo.port.setInterval("1mo"));
    expect(await go("2007-03-06")).toBe("2007-03-30");
    await page.evaluate(() => {
      window.__demo.port.setInterval("1d");
      window.__demo.port.setReplay("2007-06-01");
    });
    expect(await go("2008-01-02")).toBe("2007-06-01");
    expect(await page.evaluate(() => window.__demo.crosshair?.bar.date)).toBe("2007-06-01");
  });

  test("區間剛好容納；放不下時顯示迄日端", async ({ page }) => {
    await openDemo(page);
    const show = async (from: string, to: string) => {
      const result = await page.evaluate(([a, b]) => window.__demo.port.showBetween(a, b), [from, to] as const);
      await settle(page);
      return { ...result, view: await viewport(page) };
    };
    const fit = await show("2007-01-01", "2007-06-30");
    const series = await bars(page);
    const [first, last] = [series.findIndex((b) => b.date >= "2007-01-01"), series.findIndex((b) => b.date > "2007-06-30") - 1];
    const { right } = (await viewState(page)).plot ?? { right: 0 };
    const width = (await chartBox(page)).width - right;
    expect(fit.fits).toBe(true);
    expect(fit.view?.barWidth).toBeCloseTo(width / (last - first + 1), 1);
    expect(fit.view?.to).toBe(series[last]?.date);
    // 只有一天：放到最大仍留白，置中
    const day = await show("2007-03-02", "2007-03-02");
    expect(day.view?.barWidth).toBeCloseTo(100, 3);

    await page.setViewportSize({ width: 500, height: 720 });
    await settle(page);
    const long = await show("2006-01-02", "2008-04-18");
    expect(long.fits).toBe(false);
    expect(long.view?.barWidth).toBeCloseTo(1, 3);
    expect(long.view?.to).toBe(LAST);
  });
});

test.describe("快捷鍵與按鈕（殼層）", () => {
  test("方向鍵、Ctrl＋方向鍵、Home／End 與回到最新", async ({ page }) => {
    const mock = await openWith(page);
    await expect(latest(page)).toHaveCount(0);
    await page.keyboard.press("Home");
    await expect(latest(page)).toHaveAttribute("title", "回到最新（End）");
    await page.keyboard.press("End");
    await expect(latest(page)).toHaveCount(0);

    // 十字線停著時圖在底下移動，圖例跟著換一根
    await clickAt(page, 0.4, 0.3);
    const start = await legendDate(page).innerText();
    await page.keyboard.press("ArrowLeft");
    await expect(legendDate(page)).not.toHaveText(start);
    await page.keyboard.press("ArrowRight");
    await expect(legendDate(page)).toHaveText(start);

    await page.keyboard.press("Control+ArrowLeft");
    await page.keyboard.press("Control+ArrowLeft");
    await latest(page).click();
    await expect(latest(page)).toHaveCount(0);
    expect(mock.pageErrors).toEqual([]);
  });

  test("跳到日期：非交易日有說明，圖例顯示該日，直到滑鼠移動", async ({ page }) => {
    await openWith(page);
    await clickAt(page, 0.5, 0.5);
    await page.keyboard.press("Alt+g");
    const dialog = page.getByRole("dialog", { name: "跳到日期" });
    const field = dialog.getByLabel("日期", { exact: true });
    await expect(field).toBeFocused();
    await expect(field).toHaveValue(LAST);
    await field.fill("2007-03-04");
    await page.keyboard.press("Enter");
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText("2007-03-04 休市，已移到 2007-03-02")).toBeVisible();
    await expect(legendDate(page)).toHaveText("2007-03-02");
    await page.waitForTimeout(300);
    await expect(legendDate(page)).toHaveText("2007-03-02");
    // 焦點在圖表上，方向鍵可以接著平移，停住的那天不變
    await page.keyboard.press("ArrowLeft");
    await expect(legendDate(page)).toHaveText("2007-03-02");
    await clickAt(page, 0.2, 0.3);
    await expect(legendDate(page)).not.toHaveText("2007-03-02");

    await page.getByRole("button", { name: "跳到日期" }).click();
    await field.fill("1990-01-01");
    await dialog.getByRole("button", { name: "前往" }).click();
    await expect(page.getByText("資料從 2006-01-02 開始")).toBeVisible();
  });

  test("區間頁：起晚於迄時停用，送出後容納該區間", async ({ page }) => {
    await openWith(page);
    await page.keyboard.press("Alt+g");
    const dialog = page.getByRole("dialog", { name: "跳到日期" });
    await dialog.getByRole("button", { name: "區間" }).click();
    await dialog.getByLabel("起日").fill("2007-06-30");
    await dialog.getByLabel("迄日").fill("2007-01-01");
    await expect(dialog.getByText("起日要早於迄日")).toBeVisible();
    await expect(dialog.getByRole("button", { name: "顯示" })).toBeDisabled();
    await dialog.getByLabel("起日").fill("2006-07-03");
    await dialog.getByRole("button", { name: "顯示" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(latest(page)).toBeVisible();
  });

  test("Alt+R 回到預設：指標、線條、週期與座標不變", async ({ page }) => {
    const mock = await openWith(page, { price_scale: "log" });
    await drawTrendLine(page);
    await expect.poll(() => mock.drawings.get("2330")?.items.length).toBe(1);
    const [items, layout] = [mock.drawings.get("2330")?.items, saved(mock)];
    await page.keyboard.press("Escape");
    await page.keyboard.press("Home");
    await page.keyboard.press("Control+ArrowUp");
    const box = await page.locator(".chart-area .chart").boundingBox();
    if (!box) throw new Error("找不到圖表");
    await page.mouse.move(box.x + box.width - 15, box.y + 200);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width - 15, box.y + 260, { steps: 4 });
    await page.mouse.up();
    await expect(toggle(page, "自動")).toHaveAttribute("aria-pressed", "false");
    await page.keyboard.press("Alt+r");
    await expect(toggle(page, "自動")).toHaveAttribute("aria-pressed", "true");
    await expect(latest(page)).toHaveCount(0);
    await expect(scale(page, "對數")).toHaveAttribute("aria-pressed", "true");
    expect(mock.drawings.get("2330")?.items).toEqual(items);
    expect(saved(mock)).toEqual(layout);
  });

  test("Alt+L、Alt+P、Alt+I 與按鈕同步，反轉重整後保留", async ({ page }) => {
    const mock = await openWith(page);
    for (const [key, name] of [["Alt+l", "對數"], ["Alt+p", "%"]] as const) {
      await page.keyboard.press(key);
      await expect(scale(page, name)).toHaveAttribute("aria-pressed", "true");
      await page.keyboard.press(key);
      await expect(scale(page, "線性")).toHaveAttribute("aria-pressed", "true");
    }
    await page.keyboard.press("Alt+i");
    await expect(toggle(page, "反轉")).toHaveAttribute("aria-pressed", "true");
    await reload(page, mock, (layout) => layout.invert_scale === true);
    await expect(toggle(page, "反轉")).toHaveAttribute("aria-pressed", "true");
  });

  test("比較時線性與對數停用", async ({ page }) => {
    await openWith(page, { price_scale: "percent", compare: [{ symbol: "2317", color: "#4c6ef5" }] });
    await expect(scale(page, "線性")).toBeDisabled();
    await expect(scale(page, "對數")).toHaveAttribute("title", "比較時只能用百分比座標");
    await page.keyboard.press("Alt+l");
    await expect(scale(page, "%")).toHaveAttribute("aria-pressed", "true");
  });
});

test("反轉：價格越高位置越低，線條與標記跟著翻，成交量仍有空間", async ({ page }) => {
  await openDemo(page);
  const place = () =>
    page.evaluate(async () => {
      const { port } = window.__demo;
      const all = port.getBars();
      const [a, b] = [all.at(-30), all.at(-10)] as [(typeof all)[number], (typeof all)[number]];
      if (port.getMarkerViews().length === 0) {
        port.setMarkers([
          { date: a.date, kind: "entry", priceRaw: a.low },
          { date: b.date, kind: "exit", priceRaw: b.high },
        ]);
        port.replaceDrawings([
          { id: "11111111-1111-4111-8111-111111111111", tool: "trend_line", points: [{ time: a.date, price_raw: a.low }, { time: a.date, price_raw: a.high }], updated_at: "2026-12-01T00:00:00Z" },
        ] as never);
      }
      await new Promise((done) => setTimeout(done, 100));
      return { line: port.getDrawingViews()[0]?.anchors.map((p) => p.y ?? 0) ?? [], markers: port.getMarkerViews().map((m) => m.y ?? 0) };
    });
  const normal = await place();
  expect(normal.line[0]).toBeGreaterThan(normal.line[1] ?? 0);
  await page.evaluate(() => window.__demo.port.setInvertScale(true));
  const flipped = await place();
  expect(flipped.line[0]).toBeLessThan(flipped.line[1] ?? 0);
  expect(flipped.markers[0]).toBeCloseTo(flipped.line[0] ?? 0, 0);
  // 切換座標會重建軸，反轉仍在
  await page.evaluate(() => window.__demo.port.setPriceScale("log"));
  const log = await place();
  expect(log.line[0]).toBeLessThan(log.line[1] ?? 0);
  await page.evaluate(() => {
    window.__demo.port.setPriceScale("linear");
    window.__demo.port.setInvertScale(false);
  });
  expect(await place()).toEqual(normal);
});

test.describe("副圖", () => {
  test("拖分隔線的高度重整後保留", async ({ page }) => {
    const mock = await openWith(page, { indicators: [MACD] });
    const top = await paneTop(page, "MACD 12, 26, 9");
    const box = await area(page).boundingBox();
    if (!box) throw new Error("找不到圖表區");
    const y = box.y + top - 5;
    await page.mouse.move(box.x + 300, y);
    await page.mouse.down();
    await page.mouse.move(box.x + 300, y - 30, { steps: 3 });
    // 函式庫每 20 ms 才處理一次拖動
    await page.waitForTimeout(50);
    await page.mouse.move(box.x + 300, y - 60);
    await page.mouse.up();
    await expect.poll(() => saved(mock).indicators[0]?.pane?.height ?? 0).toBeGreaterThan(100);
    const height = saved(mock).indicators[0]?.pane?.height as number;
    expect(Math.abs(height - 160)).toBeLessThanOrEqual(3);
    const moved = await paneTop(page, "MACD 12, 26, 9");
    expect(Math.abs(moved - (top - 60))).toBeLessThanOrEqual(3);
    await reload(page, mock, (layout) => layout.indicators[0]?.pane?.height === height);
    await expect.poll(() => paneTop(page, "MACD 12, 26, 9")).toBe(moved);
  });

  test("雙擊最大化、Esc 還原；不保存", async ({ page }) => {
    const mock = await openWith(page);
    const name = "MACD 12, 26, 9";
    const top = await paneTop(page, name);
    const at = await inPane(page, name);
    await page.mouse.dblclick(at.x, at.y);
    await expect(button(page, "還原")).toBeVisible();
    await expect.poll(() => paneTop(page, name)).toBeLessThan(10);
    await expect(page.getByRole("group", { name: "RSI 14 副圖" })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect.poll(() => paneTop(page, name)).toBe(top);
    // 主圖也可以；離開也用 Esc
    await clickAt(page, 0.4, 0.5);
    await page.waitForTimeout(600);
    const box = await area(page).boundingBox();
    if (!box) throw new Error("找不到圖表區");
    await page.mouse.dblclick(box.x + box.width * 0.4, box.y + box.height * 0.45);
    await expect(page.getByRole("group", { name: `${name} 副圖` })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect.poll(() => paneTop(page, name)).toBe(top);
    expect(mock.calls.filter((call) => call === "PUT layouts")).toEqual([]);
    expect(mock.pageErrors).toEqual([]);
  });

  test("Ctrl＋雙擊收合成圖例一行，重整後保留，可再展開", async ({ page }) => {
    const mock = await openWith(page);
    const name = "MACD 12, 26, 9";
    const at = await inPane(page, name);
    await page.keyboard.down("Control");
    await page.mouse.dblclick(at.x, at.y);
    await page.keyboard.up("Control");
    const fold = async () => (await page.locator(".nav-fold").boundingBox())?.height;
    await expect.poll(fold).toBe(28);
    await reload(page, mock, (layout) => layout.indicators[2]?.pane?.collapsed === true);
    await expect.poll(fold).toBe(28);
    const folded = await inPane(page, name);
    await page.mouse.move(folded.x, folded.y - 40);
    await button(page, `展開 ${name}`).click();
    await expect(page.locator(".nav-fold")).toHaveCount(0);
    await expect.poll(() => saved(mock).indicators[2]?.pane?.collapsed).toBe(false);
  });

  test("上移與相鄰副圖交換並保存；移除", async ({ page }) => {
    const mock = await openWith(page);
    const [macd, rsi] = ["MACD 12, 26, 9", "RSI 14"];
    await expect(button(page, `上移 ${macd}`)).toBeDisabled();
    await expect(button(page, `下移 ${rsi}`)).toBeDisabled();
    const at = await inPane(page, rsi);
    await page.mouse.move(at.x, at.y);
    await button(page, `上移 ${rsi}`).click();
    await expect(button(page, `上移 ${rsi}`)).toBeDisabled();
    await expect.poll(async () => (await paneTop(page, rsi)) < (await paneTop(page, macd))).toBe(true);
    await reload(page, mock, (layout) => layout.indicators[2]?.id === "rsi");
    await expect.poll(async () => (await paneTop(page, rsi)) < (await paneTop(page, macd))).toBe(true);
    await page.mouse.move(at.x, at.y);
    await button(page, `移除 ${macd}`).last().click();
    await expect(page.getByRole("group", { name: `${macd} 副圖` })).toHaveCount(0);
    await expect.poll(() => saved(mock).indicators.map(({ id }) => id)).toEqual(["sma", "vol_ma", "rsi"]);
  });

  test("最大化與收合時仍可截圖", async ({ page }) => {
    await openDemo(page);
    const pictures = await page.evaluate(async () => {
      const { port } = window.__demo;
      port.setIndicators([{ id: "sma" }, { id: "macd", pane: { collapsed: true } }, { id: "rsi" }]);
      const wait = () => new Promise((done) => setTimeout(done, 150));
      await wait();
      const folded = await port.snapshot("收合");
      port.setPaneState({ kind: "indicator", index: 2 }, "maximized");
      await wait();
      return [folded, await port.snapshot("最大化")].map((url) => url?.length ?? 0);
    });
    for (const size of pictures) expect(size).toBeGreaterThan(10_000);
  });
});

test("圖例：雙擊名稱開設定；主圖指標超過 6 列時收起其餘", async ({ page }) => {
  await openWith(page, { indicators: [5, 10, 20, 40, 60, 120, 200, 240].map((n) => ({ id: "sma", params: { n } })) });
  const more = page.getByRole("button", { name: "其餘 2 個指標" });
  await expect(button(page, "SMA 120")).toBeVisible();
  await expect(button(page, "SMA 200")).toHaveCount(0);
  await more.click();
  await expect(button(page, "SMA 240")).toBeVisible();
  await page.getByRole("button", { name: "收起" }).click();
  await expect(more).toBeVisible();
  await button(page, "SMA 20").click();
  await expect(page.getByRole("tabpanel", { name: "自選" })).toBeVisible();
  await button(page, "SMA 20").dblclick();
  await expect(page.getByRole("dialog").getByRole("spinbutton", { name: "天數" })).toHaveValue("20");
});
