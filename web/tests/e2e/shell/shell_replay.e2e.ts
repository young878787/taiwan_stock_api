/** K 棒重播（計畫書 §1.6、P5）：不偷看未來、步進與重建一致、線條隔離、離開後復原。 */
import { expect, test, type Page } from "@playwright/test";

import type { DrawingItem } from "../../../src/data";
import { bars, mockApi, openChart, synthetic, type Dataset } from "../chart_mock";
import { PORT } from "../vite.config";
import { area, clickAt, drawingRows, drawTrendLine, mockShell, openShell, openTab, signIn, switchTo, useRealDrawings, waitForChart } from "./shell_mock";

type Event = Dataset["events"][number];
const event = (ex_date: string, prev_close: number, ref_price: number): Event => ({ ex_date, prev_close, ref_price, kind: "cash_dividend" });

const line = (id: string, points: [string, number][]): DrawingItem => ({
  id,
  tool: "trend_line",
  points: points.map(([time, price_raw]) => ({ time, price_raw })),
  created_mode: "raw",
  created_at: "2026-12-01T00:00:00Z",
});

/** 除權息在重播日之前、之後各有一次。 */
function withEvents(symbol: string, before: number, after: number): Dataset {
  const data = synthetic(symbol, 600, 250);
  const all = [...data.hist, ...data.tail];
  const at = (i: number) => event(all[i]?.date as string, all[i - 1]?.close as number, (all[i - 1]?.close as number) * 0.95);
  return { ...data, events: [at(before), at(after)] };
}

/** 重播日之後的價量與事件全部換掉，交易日不變。 */
function rewritten(data: Dataset, date: string): Dataset {
  const change = (bar: Dataset["tail"][number], i: number) =>
    bar.date <= date ? bar : { ...bar, open: 300 + i, high: 330 + i, low: 290 + i, close: 310 + i, volume: 9_000_000 + i * 1000 };
  return {
    ...data,
    hist: data.hist.map(change),
    tail: data.tail.map(change),
    events: [...data.events.filter((e) => e.ex_date <= date), event(data.tail.at(-3)?.date as string, 310, 150)],
  };
}

test.describe("圖表介面", () => {
  const ALL = ["sma", "ema", "boll", "vol_ma", "macd", "rsi", "kd"];

  test("T 之後的價量與除權息事件不同，重播畫面（含整張圖的像素）相同", async ({ browser }) => {
    const original = withEvents("2330", 400, 560);
    const date = original.tail[180]?.date as string;
    const shots: unknown[] = [];
    for (const data of [original, rewritten(original, date)]) {
      const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
      const mock = await mockApi(page, [data]);
      await openChart(page, "2330");
      const all = await bars(page);
      const result: unknown[] = [];
      for (const [interval, adjust] of [["1d", "none"], ["1d", "forward"], ["1w", "forward"], ["1mo", "none"]] as const) {
        result.push(
          await page.evaluate(
            async ([T, ids, i, a, dates]) => {
              const { port } = window.__demo;
              port.setIndicators(ids.map((id) => ({ id })));
              port.setMarkers(dates.map((d, n) => ({ date: d, kind: n % 2 ? "exit" : "entry", priceRaw: 100 })));
              port.setInterval(i);
              port.setAdjust(a);
              port.setReplay(T);
              const settle = () => new Promise((r) => setTimeout(r, 150));
              await settle();
              // 函式庫的座標軸寬度會記得先前的畫面（差幾個像素）：重新掛載、對齊同一個區間再比
              port.unmount();
              port.mount(document.querySelector(".chart") as HTMLElement);
              await settle();
              port.showSince(dates.at(-9) ?? "");
              await settle();
              return {
                state: port.getReplay(),
                bars: port.getBars(),
                latest: port.getLatest(),
                markers: port.getMarkerViews(),
                viewport: port.getViewport(),
                picture: await port.snapshot("比對"),
              };
            },
            [date, ALL, interval, adjust, all.filter((_, i) => i % 25 === 0).map((b) => b.date)] as const,
          ),
        );
      }
      expect(result).toMatchObject([{ state: { date, atEnd: false } }, {}, {}, {}]);
      shots.push(result);
      expect(mock.pageErrors).toEqual([]);
      await page.close();
    }
    expect(shots[0]).toEqual(shots[1]);
  });

  test("逐根前進（跨過除權息日）與直接跳到那一天的內容相同；離開後視窗與最新資料復原", async ({ page }) => {
    const data = withEvents("2330", 400, 505);
    const mock = await mockApi(page, [data]);
    await openChart(page, "2330");
    const start = data.tail[150]?.date as string; // 第 500 根，走 10 根跨過第 505 根
    for (const [interval, adjust, steps] of [["1d", "forward", 10], ["1w", "none", 4], ["1w", "forward", 4], ["1mo", "forward", 2]] as const) {
      const result = await page.evaluate(
        async ([T, i, a, count]) => {
          const { port } = window.__demo;
          const settle = () => new Promise((r) => setTimeout(r, 120));
          port.setInterval(i);
          port.setAdjust(a);
          await settle();
          const before = { viewport: port.getViewport(), latest: port.getLatest() };
          const read = () => ({ state: port.getReplay(), bars: port.getBars(), latest: port.getLatest() });
          port.setReplay(T);
          await settle();
          const start = port.getViewport()?.lastBarX;
          for (let n = 0; n < count; n++) port.stepReplay(1);
          await settle();
          const stepped = read();
          const moved = (port.getViewport()?.lastBarX ?? NaN) - (start ?? NaN);
          port.setReplay(null);
          await settle();
          const after = { viewport: port.getViewport(), latest: port.getLatest() };
          port.setReplay(stepped.state?.date ?? "");
          await settle();
          const jumped = read();
          port.setReplay(null);
          return { before, after, stepped, jumped, moved, gone: port.getReplay() };
        },
        [start, interval, adjust, steps] as const,
      );
      expect(result.stepped.state?.date).not.toBe(start);
      expect(result.stepped).toEqual(result.jumped);
      expect(result.after.latest).toEqual(result.before.latest);
      expect(result.after.viewport).toMatchObject({ from: result.before.viewport?.from, to: result.before.viewport?.to, barWidth: result.before.viewport?.barWidth });
      // 價格軸的寬度隨數字位數變動，容許幾個像素
      expect(Math.abs((result.after.viewport?.lastBarX ?? NaN) - (result.before.viewport?.lastBarX ?? NaN))).toBeLessThanOrEqual(6);
      expect(Math.abs(result.moved)).toBeLessThanOrEqual(6); // 前進時最後一根釘在原位
      expect(result.gone).toBeNull();
    }
    expect(mock.pageErrors).toEqual([]);
  });

  test("畫到未來的線：K 棒走到之前與之後，錨點都在同一根", async ({ page }) => {
    const data = synthetic("2330", 600, 250);
    const mock = await mockApi(page, [data]);
    const [from, to] = [data.tail[195]?.date as string, data.tail[212]?.date as string];
    mock.drawings.set("2330", { schema_version: 2, symbol: "2330", interval: "1d", items: [line("future", [[from, 100], [to, 110]])] });
    await openChart(page, "2330");
    await page.waitForFunction(() => window.__demo.port.getDrawingViews().length === 1);
    const offsets = await page.evaluate(async (T) => {
      const { port } = window.__demo;
      port.setReplay(T);
      const seen: (number | null)[] = [];
      for (let i = 0; i < 20; i++) {
        const [view] = port.getDrawingViews();
        const last = port.getViewport();
        const anchor = view?.anchors[1];
        // 錨點到最後一根的距離，加上已經走過的根數＝固定值
        seen.push(anchor?.x && last ? Math.round((anchor.x - last.lastBarX) / last.barWidth) + port.getBars().length : null);
        port.stepReplay(1);
        await new Promise((r) => setTimeout(r, 20));
      }
      return seen;
    }, data.tail[199]?.date as string);
    expect(new Set(offsets).size).toBe(1);
    expect(offsets[0]).toBe(350 + 212 + 1);
    expect(mock.pageErrors).toEqual([]);
  });

  test("點一根 K 棒：拖動平移不算點選，取消後不再回報", async ({ page }) => {
    await mockApi(page, [synthetic("2330", 600, 250)]);
    await openChart(page, "2330");
    await page.evaluate(() => {
      const target = window as unknown as { picked: string[]; stop: () => void };
      target.picked = [];
      target.stop = window.__demo.port.pickBar((date) => target.picked.push(date));
    });
    const picked = () => page.evaluate(() => (window as unknown as { picked: string[] }).picked);
    const box = await page.locator(".chart").boundingBox();
    if (!box) throw new Error("找不到圖表容器");
    await page.mouse.move(box.x + 500, box.y + 200);
    await page.mouse.down();
    await page.mouse.move(box.x + 700, box.y + 200, { steps: 5 });
    await page.mouse.up();
    expect(await picked()).toEqual([]);
    const expected = await hovered(page, box.x + 600, box.y + 200);
    await page.mouse.click(box.x + 600, box.y + 200);
    expect(await picked()).toEqual([expected]);
    await page.evaluate(() => (window as unknown as { stop: () => void }).stop());
    await page.mouse.click(box.x + 650, box.y + 200);
    expect(await picked()).toHaveLength(1);
  });
});

/** 十字線移到該處時，圖表回報的 K 棒日期。 */
async function hovered(page: Page, x: number, y: number): Promise<string | undefined> {
  await page.mouse.move(x, y);
  return page.evaluate(() => window.__demo.crosshair?.bar.date);
}

test.describe("操作", () => {
  const badge = (page: Page) => page.getByTestId("replay-badge");
  const controls = (page: Page) => page.getByRole("toolbar", { name: "重播控制" });
  const control = (page: Page, name: string) => controls(page).getByRole("button", { name, exact: true });
  const replayButton = (page: Page) => page.getByRole("button", { name: "重播", exact: true });

  /** 選日期進入重播。 */
  async function enter(page: Page, date: string): Promise<void> {
    await replayButton(page).click();
    await page.getByLabel("重播日期").fill(date);
    await page.getByRole("button", { name: "開始", exact: true }).click();
    await expect(badge(page)).toHaveText(`重播中 ${date}`);
  }

  /** 最新價放得很遠（三百多元），畫面上一出現就認得出來。 */
  const secret = () => {
    const data = withEvents("2330", 400, 560);
    return rewritten(data, data.tail[149]?.date as string);
  };
  const drawingWrites = (page: Page) => {
    const writes: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/user/drawings/") && request.method() !== "GET") writes.push(request.url());
    });
    return writes;
  };

  test("點一根 K 棒進入、步進、播放到底、離開；畫面文字不含重播日之後的日期與最新價", async ({ page }) => {
    const data = secret();
    const mock = await mockShell(page, [data]);
    await openShell(page);
    const latest = { date: data.tail.at(-1)?.date as string, price: await page.getByTestId("last-price").innerText() };
    expect(latest.price).toMatch(/^5\d\d/);
    const original = await page.getByTestId("legend-date").innerText();
    expect(original).toBe(latest.date);

    await replayButton(page).click();
    await expect(page.getByRole("toolbar", { name: "選擇重播起點" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("toolbar", { name: "選擇重播起點" })).toHaveCount(0);
    await replayButton(page).click();
    await clickAt(page, 0.3, 0.5);
    await expect(badge(page)).toBeVisible();
    await expect(area(page)).toHaveAttribute("data-replay", /^\d{4}-\d{2}-\d{2}$/);

    const text = async () => {
      const T = (await area(page).getAttribute("data-replay")) as string;
      const all = await page.locator("body").innerText();
      const dates = all.match(/\d{4}-\d{2}-\d{2}/g) ?? [];
      expect(dates.length).toBeGreaterThan(1);
      expect(dates.filter((d) => d > T)).toEqual([]);
      expect(all).not.toContain(latest.price);
      return T;
    };
    await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).blur();
    await page.mouse.move(5, 5);
    await control(page, "跳到日期").click();
    await page.getByLabel("重播日期").fill(data.tail[140]?.date as string);
    await page.getByRole("button", { name: "跳到", exact: true }).click();
    await expect(badge(page)).toHaveText(`重播中 ${data.tail[140]?.date}`);
    for (const tab of ["自選", "指標", "物件", "資料"] as const) {
      await openTab(page, tab);
      await text();
    }
    await control(page, "前進一根").click();
    await expect(badge(page)).toHaveText(`重播中 ${data.tail[141]?.date}`);
    await expect(page.getByTestId("legend-date")).toHaveText(data.tail[141]?.date as string);
    await expect(page.getByTestId("last-price")).toHaveText(String(data.tail[141]?.close).replace(/0+$/, ""));
    await control(page, "後退一根").click();
    expect(await text()).toBe(data.tail[140]?.date);

    // 鍵盤：剛才用滑鼠點過的按鈕還有焦點，空白鍵仍是播放
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("ArrowLeft");
    await expect(badge(page)).toHaveText(`重播中 ${data.tail[141]?.date}`);
    await control(page, "播放速度").click();
    await page.getByRole("menuitemradio", { name: "每秒 10 根" }).click();
    await page.keyboard.press("Space");
    await expect(control(page, "暫停")).toBeVisible();
    await expect.poll(() => area(page).getAttribute("data-replay")).not.toBe(data.tail[141]?.date);
    await page.keyboard.press("Shift+ArrowDown");
    await expect(control(page, "播放")).toBeVisible();
    const paused = await text();
    await page.waitForTimeout(300);
    expect(await text()).toBe(paused);

    // 輸入框裡的按鍵不影響重播
    await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).fill("23");
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("Space");
    expect(await area(page).getAttribute("data-replay")).toBe(paused);
    await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).fill("");
    await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).blur();

    await control(page, "跳到最新").click();
    await expect(badge(page)).toHaveText(`重播中 ${latest.date}`);
    await control(page, "後退一根").click();
    await control(page, "後退一根").click();
    await control(page, "播放").click();
    await expect(badge(page)).toHaveText(`重播中 ${latest.date}`);
    await expect(control(page, "播放")).toBeDisabled();
    await control(page, "離開重播").click();
    await expect(badge(page)).toHaveCount(0);
    await expect(controls(page)).toHaveCount(0);
    await expect(page.getByTestId("last-price")).toHaveText(latest.price);
    await expect(page.getByRole("contentinfo")).toContainText("資料至 2026-12-18");
    expect(mock.pageErrors).toEqual([]);
  });

  test("切週期、復權、顯示區間都保留重播日；截圖用重播日；換標的即離開", async ({ page }) => {
    const data = secret();
    const mock = await mockShell(page, [data, synthetic("2317", 600, 250)]);
    await openShell(page);
    // 週三：週 K、月 K 都還沒走完
    const T = data.tail.slice(100, 140).find((b) => new Date(b.date).getUTCDay() === 3)?.date as string;
    await enter(page, T);
    for (const name of ["週", "月", "日"]) {
      await page.getByRole("group", { name: "週期" }).getByRole("button", { name, exact: true }).click();
      await expect(badge(page)).toHaveText(`重播中 ${T}`);
      await expect(page.getByTestId("legend-date")).toHaveText(T);
    }
    const close = data.tail.find((b) => b.date === T)?.close as number;
    await page.getByRole("button", { name: "前復權" }).click();
    await expect(badge(page)).toHaveText(`重播中 ${T}`);
    await expect(page.getByTestId("last-price")).toHaveText(close.toFixed(2)); // T 日收盤＝當時的真實價
    await page.getByRole("group", { name: "顯示區間" }).getByRole("button", { name: "5年" }).click();
    await expect(area(page)).toHaveAttribute("data-interval", "1w");
    await expect(page.getByTestId("legend-date")).toHaveText(T);
    await control(page, "前進一根").click();
    const friday = new Date(Date.parse(T) + 2 * 86_400_000).toISOString().slice(0, 10);
    await expect(badge(page)).toHaveText(`重播中 ${friday}`); // 先走完這一週

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "匯出" }).click();
    await page.getByRole("menuitem", { name: "下載圖片" }).click();
    expect((await download).suggestedFilename()).toBe(`2330_1w_replay_${friday}.png`);

    await switchTo(page, "2317", "2317");
    await expect(badge(page)).toHaveCount(0);
    await expect(page.getByTestId("legend-date")).toHaveText("2008-04-18");
    expect(mock.pageErrors).toEqual([]);
  });

  test("線條隔離：舊線預設隱藏、新線不送出；離開時可丟棄或保留", async ({ page }) => {
    const data = synthetic("2330", 600, 250);
    const mock = await mockShell(page, [data, synthetic("2317", 600, 250)]);
    await openShell(page);
    await drawTrendLine(page);
    await expect.poll(() => mock.drawings.get("2330")?.items.length).toBe(1);
    const saved = structuredClone(mock.drawings.get("2330"));
    const writes = drawingWrites(page);
    const undo = page.getByRole("button", { name: "復原", exact: true });

    await enter(page, data.tail[180]?.date as string);
    await expect(drawingRows(page)).toHaveCount(0);
    await expect(undo).toBeDisabled();
    await drawTrendLine(page, 0.3);
    await expect(drawingRows(page)).toHaveCount(1);
    await expect(page.getByTestId("sync-status")).toHaveText("重播中畫的線不存檔");
    await page.keyboard.press("Control+z");
    await expect(drawingRows(page)).toHaveCount(0);
    await page.keyboard.press("Control+Shift+z");
    await expect(drawingRows(page)).toHaveCount(1);
    await control(page, "顯示原有線條").click();
    await expect(drawingRows(page)).toHaveCount(2);
    // 原有線條是唯讀副本：在重播中刪掉也不影響存檔
    await drawingRows(page).last().getByRole("button").first().click(); // 清單上層在前，原有的在最後
    await page.keyboard.press("Delete");
    await expect(drawingRows(page)).toHaveCount(1);

    await control(page, "離開重播").click();
    const prompt = page.getByRole("alertdialog", { name: "離開重播" });
    await expect(prompt).toContainText("重播中畫了 1 條線");
    await page.keyboard.press("Escape");
    await expect(badge(page)).toBeVisible();
    await page.waitForTimeout(400); // 超過存檔的合併時間
    expect(writes).toEqual([]);
    await control(page, "離開重播").click();
    await expect(prompt.getByRole("button", { name: "丟棄" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(badge(page)).toHaveCount(0);
    await expect(drawingRows(page)).toHaveCount(1);
    await page.waitForTimeout(400);
    expect(writes).toEqual([]);
    expect(mock.drawings.get("2330")).toEqual(saved);
    await expect(undo).toBeEnabled(); // 正式的復原堆疊還在

    // 換標的時也先問；保留的線存進原本那一檔
    await enter(page, data.tail[180]?.date as string);
    await drawTrendLine(page, 0.3);
    await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).fill("2317");
    await expect(page.getByRole("option").first()).toContainText("2317");
    await page.keyboard.press("Enter");
    await expect(prompt).toBeVisible(); // 選標的的那一下 Enter 不會順便按到「丟棄」
    await prompt.getByRole("button", { name: "保留到圖表" }).click();
    await expect(area(page)).toHaveAttribute("data-symbol", "2317");
    await expect.poll(() => mock.drawings.get("2330")?.items.length).toBe(2);
    await expect(drawingRows(page)).toHaveCount(0);
    await switchTo(page, "2330", "2330");
    await expect(drawingRows(page)).toHaveCount(2);
    expect(mock.pageErrors).toEqual([]);
  });

  test("重播中別處改了線條：不混入畫面，離開後看到最新的（真實後端）", async ({ browser }) => {
    const data = synthetic("2412", 600, 250);
    const device = async () => {
      const page = await browser.newPage({ baseURL: `http://127.0.0.1:${PORT}`, viewport: { width: 1280, height: 720 } });
      const user = await signIn(page.context());
      await mockShell(page, [data], { user });
      await useRealDrawings(page);
      await page.addInitScript((key) => localStorage.setItem(key, JSON.stringify({ symbol: "2412" })), `kstock.session:${user.user_id}`);
      return page;
    };
    const [a, b] = [await device(), await device()];
    for (const page of [a, b]) {
      await openShellAt(page, "2412");
      await openTab(page, "物件");
    }
    const writes = drawingWrites(b);
    await enter(b, data.tail[180]?.date as string);
    const pulled = b.waitForResponse((r) => /drawings\/2412\?since_rev/.test(r.url()));
    await drawTrendLine(a);
    await pulled;
    await b.waitForTimeout(200);
    await expect(drawingRows(b)).toHaveCount(0);
    await control(b, "離開重播").click();
    await expect(drawingRows(b)).toHaveCount(1);
    expect(writes).toEqual([]);
    await a.context().close();
    await b.context().close();
  });

  test("手機寬度：控制列放得下、按得到", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const data = synthetic("2330", 600, 250);
    const mock = await mockShell(page, [data]);
    await openShell(page);
    await enter(page, data.tail[150]?.date as string);
    await control(page, "前進一根").click();
    await expect(badge(page)).toHaveText(`重播中 ${data.tail[151]?.date}`);
    const box = await controls(page).boundingBox();
    expect(box && box.x >= 0 && box.x + box.width <= 390).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await control(page, "離開重播").click();
    await expect(badge(page)).toHaveCount(0);
    expect(mock.pageErrors).toEqual([]);
  });
});

async function openShellAt(page: Page, symbol: string): Promise<void> {
  await page.goto("/");
  await waitForChart(page, symbol);
}
