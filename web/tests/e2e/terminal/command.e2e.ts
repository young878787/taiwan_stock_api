/** 外殼（第二期 §1.5）：指令面板、資料視窗、匯出、載入／空／錯誤狀態、首次提示、無障礙、手機。 */
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { synthetic, type Dataset } from "../chart_mock";
import { area, datasets, mockShell, openShell, openTab, waitForChart, type ShellMock } from "../shell/shell_mock";

const palette = (page: Page) => page.getByRole("dialog", { name: "指令面板" });
const field = (page: Page) => page.getByRole("combobox", { name: "搜尋標的、週期或指令" });
const options = (page: Page) => palette(page).getByRole("option");
const current = (page: Page) => palette(page).locator('[role=option][aria-selected="true"]');
const layoutOf = (mock: ShellMock) => [...mock.layouts.values()][0];

/** 資料視窗的內容：欄名 → 顯示的文字。 */
const dataWindow = (page: Page) =>
  page
    .getByTestId("data-window")
    .locator(".cmd-data-row")
    .evaluateAll((rows) => Object.fromEntries(rows.map((row) => [row.children[0]?.textContent ?? "", row.children[1]?.textContent ?? ""])));

/** 匯出選單的一項；CSV 用 Python 標準庫讀回。 */
async function exportCsv(page: Page, scope: "畫面範圍" | "全部") {
  const waiting = page.waitForEvent("download");
  await page.getByRole("button", { name: "匯出" }).click();
  await page.getByRole("menuitem", { name: `下載 CSV（${scope}）` }).click();
  const download = await waiting;
  const raw = readFileSync(await download.path());
  const script = "import csv,io,json,sys; print(json.dumps(list(csv.reader(io.StringIO(sys.stdin.buffer.read().decode('utf-8-sig'), newline='')))))";
  const { stdout } = spawnSync("python3", ["-I", "-c", script], { input: raw, encoding: "utf-8", maxBuffer: 1 << 24 });
  return { name: download.suggestedFilename(), raw, rows: JSON.parse(stdout) as string[][] };
}

/** date 之後的價量全部換掉，交易日不變。 */
function rewritten(data: Dataset, date: string): Dataset {
  const change = (bar: Dataset["tail"][number], i: number) =>
    bar.date <= date ? bar : { ...bar, open: 300 + i, high: 330 + i, low: 290 + i, close: 310 + i, volume: 9_000_000 + i * 1000 };
  return { ...data, hist: data.hist.map(change), tail: data.tail.map(change) };
}

async function enterReplay(page: Page, date: string): Promise<void> {
  await page.getByRole("button", { name: "重播", exact: true }).click();
  await page.getByLabel("重播日期").fill(date);
  await page.getByRole("button", { name: "開始", exact: true }).click();
  await expect(page.getByTestId("replay-badge")).toHaveText(`重播中 ${date}`);
}

test.describe("指令面板", () => {
  test("直接打字：一個字都不掉，Enter 換標的；剛點過的按鈕有焦點時也可以", async ({ page }) => {
    const mock = await mockShell(page);
    await openShell(page);
    await page.keyboard.type("2317");
    await expect(field(page)).toBeFocused();
    await expect(field(page)).toHaveValue("2317");
    await expect(current(page)).toContainText("鴻海");
    await page.keyboard.press("Enter");
    await expect(palette(page)).toBeHidden();
    await waitForChart(page, "2317");

    await page.getByRole("button", { name: "週", exact: true }).click();
    await expect(area(page)).toHaveAttribute("data-interval", "1w");
    // 滑鼠點過的按鈕不留焦點，用鍵盤移到按鈕上
    await page.getByRole("button", { name: "週", exact: true }).focus();
    await page.keyboard.type("1d");
    await expect(field(page)).toHaveValue("1d");
    await expect(current(page)).toContainText("切換到日 K");
    await page.keyboard.press("Enter");
    // 焦點回到「週」按鈕，但同一次 Enter 不能把它按下去
    await expect(page.getByRole("button", { name: "週", exact: true })).toBeFocused();
    await expect(area(page)).toHaveAttribute("data-interval", "1d");
    expect(mock.pageErrors).toEqual([]);
  });

  test("注音第一鍵落在輸入框，組字中 Enter 不執行、不閃「找不到」", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Process", code: "KeyW", windowsVirtualKeyCode: 229 });
    await expect(field(page)).toBeFocused();
    await cdp.send("Input.imeSetComposition", { text: "ㄊ", selectionStart: 1, selectionEnd: 1 });
    await expect(field(page)).toHaveValue("ㄊ");
    await expect(palette(page).getByText(/找不到/)).toHaveCount(0);
    await field(page).dispatchEvent("keydown", { key: "Enter", isComposing: true });
    await expect(palette(page)).toBeVisible();
    await cdp.send("Input.insertText", { text: "台積" });
    await expect(field(page)).toHaveValue("台積");
    await expect(current(page)).toContainText("2330");
  });

  test("Ctrl+K：最近看過與常用指令；套用樣版；找不到；逗號只列週期", async ({ page }) => {
    const mock = await mockShell(page);
    await openShell(page);
    await page.keyboard.type("2317");
    await page.keyboard.press("Enter");
    await waitForChart(page, "2317");

    await page.keyboard.press("Control+k");
    const recent = palette(page).getByRole("group", { name: "最近看過" }).getByRole("option");
    await expect(recent).toHaveCount(1);
    await expect(recent).toContainText("2330");
    await expect(palette(page).getByRole("group", { name: "指令" }).getByRole("option")).toHaveCount(8);

    await page.keyboard.type("均線組");
    await expect(current(page)).toHaveText("套用「均線組」");
    await page.keyboard.press("Enter");
    await expect.poll(() => layoutOf(mock)?.indicators.map(({ id, params }) => `${id}${params?.n ?? ""}`)).toEqual([
      "sma5", "sma10", "sma20", "sma60", "sma120", "sma240", "vol_ma",
    ]);
    await expect(page.getByRole("status").filter({ hasText: "已套用「均線組」" })).toBeVisible();

    await page.keyboard.press("Control+k");
    await expect(field(page)).toHaveValue("");
    await page.keyboard.type("zzz");
    await expect(palette(page).getByText("找不到「zzz」")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(palette(page)).toBeHidden();

    await page.keyboard.press(",");
    await expect(field(page)).toHaveValue("");
    await expect(options(page)).toHaveText([/切換到15分 K/, /切換到1時 K/, /切換到4時 K/, /切換到日 K/, /切換到週 K/, /切換到月 K/]);
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("Enter");
    await expect(area(page)).toHaveAttribute("data-interval", "1mo");
  });

  test("焦點不外流，關閉後回到原處；輸入框裡打字不開面板", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    const origin = page.getByRole("button", { name: "指標", exact: true });
    await origin.focus();
    await page.keyboard.press("Control+k");
    for (let i = 0; i < 6; i++) {
      await page.keyboard.press("Tab");
      // 離開網頁（瀏覽器介面）時 activeElement 是 body，不算跑到後面的畫面
      expect(await page.evaluate(() => document.activeElement === document.body || Boolean(document.activeElement?.closest(".cmd-palette")))).toBe(true);
    }
    await field(page).focus();
    await page.keyboard.press("Escape");
    await expect(origin).toBeFocused();
    await page.keyboard.press("Control+k");
    await page.mouse.click(5, 700);
    await expect(palette(page)).toBeHidden();
    await expect(origin).toBeFocused();

    await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).focus();
    await page.keyboard.type("23");
    await expect(palette(page)).toBeHidden();
  });

  test("指令改的是既有設定；手機以外都有快捷鍵說明", async ({ page }) => {
    const mock = await mockShell(page);
    await openShell(page);
    const run = async (text: string, name: string | RegExp) => {
      await page.keyboard.press("Control+k");
      await page.keyboard.type(text);
      await expect(current(page)).toContainText(name);
      await page.keyboard.press("Enter");
      await expect(palette(page)).toBeHidden();
    };
    await run("對數", "對數座標");
    await expect(area(page)).toHaveAttribute("data-scale", "log");
    await run("前復權", "顯示前復權");
    await expect(area(page)).toHaveAttribute("data-adjust", "forward");
    await run("美國線", "美國線");
    await run("反轉", "反轉座標");
    await run("融資", "融資融券");
    await expect.poll(() => layoutOf(mock)).toMatchObject({ chart_type: "ohlc", invert_scale: true, chips: [{ kind: "margin", series: "margin_balance" }] });
    await run("反轉", "取消反轉座標");
    await run("融資", "移除融資融券副圖");
    await expect.poll(() => layoutOf(mock)).toMatchObject({ invert_scale: false, chips: [] });
    const legendColor = () => page.locator(".legend-row span[style]").first().evaluate((node) => getComputedStyle(node).color);
    const light = await legendColor();
    await run("主題", "切換成深色主題");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    // 不必等滑鼠移動，圖例數值就換成深色主題的顏色
    await expect.poll(legendColor).not.toBe(light);
    await run("快捷鍵", "快捷鍵說明");
    const help = page.getByRole("dialog", { name: "快捷鍵" });
    await expect(help).toContainText("直接打字換標的");
    await expect(help).toContainText("新增指標");
    await page.keyboard.press("Escape");
    await run("系統頁", "系統頁");
    await expect(page).toHaveURL(/#\/system$/);
    expect(mock.pageErrors).toEqual([]);
  });
});

test.describe("資料視窗與匯出", () => {
  test("十字線那根的值與 CSV 同一天相同；移出圖表回到最後一根；點一下複製", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const mock = await mockShell(page);
    await openShell(page);
    await openTab(page, "資料");
    const last = await dataWindow(page);
    expect(last.日期).toBe("2008-04-18");
    const box = await page.locator(".chart-area .chart").boundingBox();
    if (!box) throw new Error("找不到圖表");
    await page.mouse.move(box.x + box.width * 0.4, box.y + 150);
    await expect.poll(async () => (await dataWindow(page)).日期).not.toBe(last.日期);
    const hovered = await dataWindow(page);

    const { name, raw, rows } = await exportCsv(page, "全部");
    const [head, ...body] = rows as [string[], ...string[][]];
    expect([...raw.subarray(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(body).toHaveLength(600);
    expect(head.slice(0, 7)).toEqual(["日期", "開", "高", "低", "收", "成交量(股)", "成交金額(元)"]);
    expect(name).toBe(`2330_1d_原始價_${body[0]?.[0]?.replaceAll("-", "")}_20080418.csv`);
    const row = body.find(([date]) => date === hovered.日期) as string[];
    expect(Number(hovered.收)).toBe(Number(row[4]));
    expect(hovered["成交量（張）"]).toBe((Number(row[5]) / 1000).toLocaleString("en-US"));
    expect(hovered["成交金額（億元）"]).toBe((Number(row[6]) / 1e8).toFixed(2));
    // CSV 與畫面拿到的資料逐值相同
    const data = synthetic("2330", 600, 250);
    expect(body.map((r) => r.slice(0, 6))).toEqual([...data.hist, ...data.tail].map((b) => [b.date, b.open, b.high, b.low, b.close, b.volume].map(String)));

    const visible = await exportCsv(page, "畫面範圍");
    expect(visible.rows.length).toBeGreaterThan(10);
    expect(visible.rows.length).toBeLessThan(rows.length);

    await page.mouse.move(box.x + 100, box.y - 30);
    await expect.poll(() => dataWindow(page)).toEqual(last);
    await page.getByTestId("data-window").getByRole("button", { name: /^收/ }).click();
    await expect(page.getByRole("status").filter({ hasText: `已複製 ${last.收}` })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(last.收);
    expect(mock.pageErrors).toEqual([]);
  });

  test("複製圖片放進剪貼簿；Alt+S 下載；瀏覽器拒絕時說明", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await mockShell(page);
    await openShell(page);
    const copy = async () => {
      await page.getByRole("button", { name: "匯出" }).click();
      await page.getByRole("menuitem", { name: "複製圖片" }).click();
    };
    await copy();
    await expect(page.getByRole("status").filter({ hasText: "已複製圖片" })).toBeVisible();
    expect(await page.evaluate(async () => (await navigator.clipboard.read())[0]?.types)).toEqual(["image/png"]);
    const download = page.waitForEvent("download");
    await page.keyboard.press("Alt+s");
    expect((await download).suggestedFilename()).toBe("2330_1d_2008-04-18.png");
    await page.evaluate(() => (navigator.clipboard.write = () => Promise.reject(new Error("denied"))));
    await copy();
    await expect(page.getByRole("alert")).toHaveText("無法複製，請改用下載");
  });

  test("不是安全連線時，複製圖片停用並說明", async ({ page }) => {
    await page.addInitScript(() => Object.defineProperty(window, "isSecureContext", { value: false }));
    await mockShell(page);
    await openShell(page);
    await page.getByRole("button", { name: "匯出" }).click();
    const item = page.getByRole("menuitem", { name: "複製圖片" });
    await expect(item).toBeDisabled();
    await expect(item).toHaveAttribute("title", "需以 HTTPS 或 localhost 開啟");
  });

  test("重播日之後的資料全部換掉，資料視窗、CSV、圖表摘要逐值不變", async ({ browser }) => {
    const original = synthetic("2330", 600, 250);
    const date = original.tail[180]?.date as string;
    const results: unknown[] = [];
    for (const data of [original, rewritten(original, date)]) {
      const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
      await mockShell(page, [data]);
      await openShell(page);
      await openTab(page, "資料");
      await enterReplay(page, date);
      const seen: unknown[] = [];
      for (const interval of ["日", "週", "月"]) {
        await page.getByRole("group", { name: "週期" }).getByRole("button", { name: interval, exact: true }).click();
        await page.mouse.move(5, 5);
        await expect(page.getByTestId("replay-badge")).toHaveText(`重播中 ${date}`);
        const { name, rows } = await exportCsv(page, "全部");
        expect(name).toMatch(new RegExp(`_${date.replaceAll("-", "")}_重播\\.csv$`));
        expect(rows.at(-1)?.[0]).toBe(date);
        seen.push(rows, await dataWindow(page), await page.locator(".chart-area .chart").getAttribute("aria-label"));
      }
      results.push(seen);
      await page.close();
    }
    expect(results[0]).toEqual(results[1]);
  });
});

test.describe("載入、空、錯誤", () => {
  test("骨架超過 150 ms 才看得見；朗讀載入中的代碼", async ({ page }) => {
    await mockShell(page);
    let release = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/2330/meta*", async (route) => {
      await gate;
      await route.fallback();
    });
    await page.route(/\/(serve|api\/v2)\/.*2330/, async (route) => {
      await gate;
      await route.fallback();
    });
    await page.goto("/");
    const skeleton = page.getByRole("status").filter({ hasText: "載入中 2330" });
    await expect(skeleton).toBeVisible();
    const { delay, name } = await skeleton.evaluate((node) => {
      const style = getComputedStyle(node);
      return { delay: style.animationDelay, name: style.animationName };
    });
    expect({ delay, name }).toEqual({ delay: "0.15s", name: "shell-appear" });
    release();
    await waitForChart(page, "2330");
    await expect(skeleton).toHaveCount(0);
  });

  test("沒有這檔：搜尋其他標的；連不上：重試", async ({ page }) => {
    const mock = await mockShell(page);
    await openShell(page);
    await page.keyboard.type("2454");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert")).toContainText("沒有 2454 的資料");
    await page.getByRole("button", { name: "搜尋其他標的" }).click();
    await expect(field(page)).toBeFocused();
    mock.offline = true;
    await page.keyboard.type("2317");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert")).toContainText("連不上伺服器");
    mock.offline = false;
    await page.getByRole("button", { name: "重試" }).click();
    await waitForChart(page, "2317");
  });

  test("空清單、空指標、空線條各有下一步", async ({ page }) => {
    const mock = await mockShell(page);
    await openShell(page);
    await openTab(page, "自選");
    await expect(page.getByText("還沒有自選股")).toBeVisible();
    await page.getByRole("button", { name: "加入 2330" }).click();
    await expect.poll(() => [...mock.watchlists.values()].map((w) => w.symbols)).toEqual([["2330"]]);
    await expect(page.getByText("還沒有自選股")).toHaveCount(0);

    await openTab(page, "指標");
    const remove = page.getByRole("tabpanel").getByRole("button", { name: /^移除/ });
    while ((await remove.count()) > 0) await remove.first().click();
    await expect(page.getByText("還沒有指標")).toBeVisible();
    await page.getByRole("button", { name: "套用均線組" }).click();
    await expect.poll(() => layoutOf(mock)?.indicators.length).toBe(7);

    await openTab(page, "物件");
    await expect(page.getByText("還沒有線條")).toBeVisible();
    await expect(page.getByText(/按 Alt\+T 畫趨勢線/)).toBeVisible();
  });

  test("首次提示：按過「知道了」就不再出現，不擋圖表操作", async ({ page }) => {
    await mockShell(page, datasets(), { firstRun: true });
    await openShell(page);
    const tips = page.getByRole("complementary", { name: "操作提示" });
    await expect(tips.getByRole("listitem")).toHaveText(["直接打字換標的", "滾輪縮放、拖曳平移", "按 ? 看全部快捷鍵"]);
    await page.keyboard.type("2317");
    await page.keyboard.press("Enter");
    await waitForChart(page, "2317");
    await expect(tips).toBeVisible();
    await tips.getByRole("button", { name: "知道了" }).click();
    await expect(tips).toHaveCount(0);
    await page.reload();
    await waitForChart(page, "2317");
    await expect(tips).toHaveCount(0);
  });
});

test.describe("無障礙", () => {
  test("重播中往回跳，圖表摘要不留著較晚那天的收盤", async ({ page }) => {
    const data = synthetic("2330", 600, 250);
    const [early, late] = [data.tail[100]?.date as string, data.tail[180]?.date as string];
    await mockShell(page, [data]);
    await openShell(page);
    const chart = page.locator(".chart-area .chart");
    await enterReplay(page, late);
    await expect(chart).toHaveAttribute("aria-label", new RegExp(late));
    await page.getByRole("toolbar", { name: "重播控制" }).getByRole("button", { name: "跳到日期", exact: true }).click();
    await page.getByLabel("重播日期").fill(early);
    await page.getByRole("button", { name: "跳到", exact: true }).click();
    await expect(chart).toHaveAttribute("aria-label", new RegExp(early));
    await page.getByRole("button", { name: "離開重播", exact: true }).click();
    await expect(chart).toHaveAttribute("aria-label", /2008-04-18/);
  });

  test("圖表文字摘要只在換標的、換週期時更新", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    const chart = page.locator(".chart-area .chart");
    await expect(chart).toHaveAttribute("role", "img");
    const daily = await chart.getAttribute("aria-label");
    expect(daily).toMatch(/^2330 .+ 日 K，2008-04-18 收 [\d.]+，(漲|跌) [\d.]+%$/);
    await chart.hover({ position: { x: 300, y: 150 } });
    expect(await chart.getAttribute("aria-label")).toBe(daily);
    await page.getByRole("button", { name: "週", exact: true }).click();
    await expect(chart).toHaveAttribute("aria-label", / 週 K，2008-04-18 收 /);
  });

  test("直軌的分頁用方向鍵切換，只佔一個 Tab 停留點", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    await openTab(page, "自選");
    await page.getByRole("tab", { name: "自選" }).focus();
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("tab", { name: "指標" })).toBeFocused();
    await expect(page.getByRole("tab", { name: "指標" })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowUp");
    await page.keyboard.press("ArrowUp");
    await expect(page.getByRole("tab", { selected: true })).toBeFocused();
    expect(await page.getByRole("tab").evaluateAll((tabs) => tabs.filter((tab) => (tab as HTMLElement).tabIndex === 0).length)).toBe(1);
    await expect(area(page)).toHaveAttribute("data-symbol", "2330");
  });

  test("系統設定減少動態時沒有轉場與動畫", async ({ page }) => {
    const moving = () =>
      page.evaluate(() =>
        [...document.querySelectorAll("*")].filter((node) => {
          const { transitionDuration, animationDuration, scrollBehavior } = getComputedStyle(node);
          return [transitionDuration, animationDuration].some((list) => list.split(",").some((value) => parseFloat(value) > 0)) || scrollBehavior === "smooth";
        }).length,
      );
    await mockShell(page);
    await openShell(page);
    // 先確認量得到：平常確實有轉場
    expect(await moving()).toBeGreaterThan(0);
    await page.emulateMedia({ reducedMotion: "reduce" });
    expect(await moving()).toBe(0);
    await page.keyboard.press("Control+k");
    expect(await moving()).toBe(0);
  });
});

/** 頁面有沒有水平捲動。 */
const overflow = (page: Page) =>
  page.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth);

for (const width of [1280, 1920]) {
  test(`寬 ${width}：看盤、回測、研究、系統頁都沒有水平捲動`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await mockShell(page);
    await openShell(page);
    for (const hash of ["#/", "#/backtest", "#/research", "#/system"]) {
      await page.evaluate((to) => (location.hash = to), hash);
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(100);
      expect(await overflow(page), hash).toBeLessThanOrEqual(0);
    }
  });
}

test.describe("手機 390×844", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  /** 看得到又點得到、但小於 40×40 的控制項。 */
  const small = (page: Page) =>
    page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>("button, a[href], select, [role=tab]")].flatMap((node) => {
        const box = node.getBoundingClientRect();
        if (box.width === 0 || !node.checkVisibility({ visibilityProperty: true, opacityProperty: true })) return [];
        return box.width < 39.5 || box.height < 39.5
          ? [`${node.getAttribute("aria-label") ?? node.textContent} ${Math.round(box.width)}×${Math.round(box.height)}`]
          : [];
      }),
    );

  test("各畫面沒有水平捲動，按鈕至少 40×40", async ({ page }) => {
    const mock = await mockShell(page, datasets(), { firstRun: true });
    await openShell(page);
    const check = async (where: string) => {
      await page.waitForTimeout(100);
      expect(await overflow(page), where).toBeLessThanOrEqual(0);
      expect(await small(page), where).toEqual([]);
    };
    await check("看盤");
    await page.getByRole("button", { name: "知道了" }).tap();
    for (const tab of ["自選", "指標", "物件", "資料"] as const) {
      await openTab(page, tab);
      await check(tab);
      if (tab === "自選") {
        await page.getByRole("button", { name: "加入 2330" }).tap();
        await check("自選有一檔");
      }
    }
    await page.getByRole("tab", { name: "資料" }).tap();
    await page.getByRole("button", { name: "更多" }).tap();
    await expect(page.getByRole("menuitem")).toHaveText(["比較", /下載圖片/, "複製圖片", "下載 CSV（畫面範圍）", "下載 CSV（全部）"]);
    await check("更多");
    await page.keyboard.press("Escape");
    for (const hash of ["#/backtest", "#/research", "#/system"]) {
      await page.evaluate((to) => (location.hash = to), hash);
      await page.waitForLoadState("networkidle"); // 分頁的程式是開了才下載
      await check(hash);
    }
    // 回測頁的端點不在這份假 API 裡
    expect(mock.pageErrors.filter((m) => !m.includes("Failed to load resource"))).toEqual([]);
  });

  test("長按：圖例改成頂端一行，再點一下恢復；平移縮放不捲動整頁", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    const cdp = await page.context().newCDPSession(page);
    const box = await page.locator(".chart-area .chart").boundingBox();
    if (!box) throw new Error("找不到圖表");
    const [x, y] = [box.x + box.width * 0.4, box.y + 160];
    const touch = (type: "touchStart" | "touchMove" | "touchEnd", ...points: [number, number][]) =>
      cdp.send("Input.dispatchTouchEvent", { type, touchPoints: points.map(([px, py], id) => ({ x: px, y: py, id })) });

    const date = page.getByTestId("legend-date");
    const latest = await date.innerText();
    await touch("touchStart", [x, y]);
    await expect(area(page)).toHaveAttribute("data-inspecting", "true");
    await expect(date).not.toHaveText(latest);
    await touch("touchEnd");
    const line = page.locator(".legend");
    const [top, row] = [await line.boundingBox(), await page.locator(".legend-main").boundingBox()];
    expect(top?.width).toBeCloseTo(box.width, 0);
    expect(row?.height).toBeLessThan(26);
    expect(await page.locator(".legend-main").evaluate((node) => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(0);
    await page.touchscreen.tap(x, y + 40);
    await expect(area(page)).not.toHaveAttribute("data-inspecting", "true");

    const scroll = () => page.evaluate(() => [window.scrollX, window.scrollY, window.visualViewport?.scale]);
    const still = await scroll();
    await touch("touchStart", [x, y]);
    for (let i = 1; i <= 6; i++) await touch("touchMove", [x + i * 12, y + i * 20]);
    await touch("touchEnd");
    await touch("touchStart", [x - 40, y], [x + 40, y]);
    for (let i = 1; i <= 6; i++) await touch("touchMove", [x - 40 - i * 6, y], [x + 40 + i * 6, y]);
    await touch("touchEnd");
    expect(await scroll()).toEqual(still);
  });

  test("副圖按鈕點到該副圖才出現；第一下不會誤觸", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    await openTab(page, "指標");
    await page.getByRole("button", { name: "新增指標" }).tap();
    await page.getByRole("searchbox").fill("RSI");
    await page.getByRole("list", { name: "可加入的指標" }).getByText("相對強弱").tap();
    await page.keyboard.press("Escape");
    await page.getByRole("tab", { name: "指標" }).tap(); // 收起抽屜
    const group = page.getByRole("group", { name: "RSI 14 副圖" });
    await expect(group).toHaveCSS("opacity", "0");
    const remove = await group.getByRole("button", { name: /^移除/ }).boundingBox();
    if (!remove) throw new Error("找不到副圖");
    const at = [remove.x + remove.width / 2, remove.y + remove.height / 2] as const;
    await page.touchscreen.tap(...at);
    await expect(group).toHaveCSS("opacity", "1");
    await page.waitForTimeout(400);
    await expect(group).toBeVisible();
    await page.touchscreen.tap(at[0], at[1] - 200);
    await expect(group).toHaveCSS("opacity", "0");
  });

  test("指令面板全螢幕，可用「取消」關閉", async ({ page }) => {
    await mockShell(page);
    await openShell(page);
    await page.keyboard.press("Control+k");
    expect(await palette(page).boundingBox()).toMatchObject({ x: 0, y: 0, width: 390, height: 844 });
    await field(page).fill("快捷鍵");
    await expect(palette(page).getByText("快捷鍵說明")).toHaveCount(0);
    await page.getByRole("button", { name: "取消" }).tap();
    await expect(palette(page)).toBeHidden();
  });
});
