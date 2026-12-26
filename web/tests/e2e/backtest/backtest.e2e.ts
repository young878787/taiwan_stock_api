/** 回測頁：積木表單、送出與輪詢、取消、結果呈現、K 線跳轉、明細篩選與匯出、歷史紀錄。 */
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../chart_mock";
import { contract, DATA, day, job, JOB_ID, PERIOD, result, serveBacktest, TRADES, type Job, type Server } from "./backtest_mock";

const DONE = job("done", { result: result() });

async function serve(page: Page, replies: Job[], postError?: { status: number; detail: unknown }): Promise<Server & { pageErrors: string[] }> {
  const { pageErrors } = await mockApi(page, DATA);
  return Object.assign(await serveBacktest(page, replies, postError), { pageErrors });
}

async function fill(page: Page, query = ""): Promise<void> {
  await page.goto(`/backtest-demo.html?symbol=2330&poll=20${query}`);
  await page.getByLabel("起始日").fill(day(0));
  await page.getByLabel("結束日").fill(day(-1));
}

const submit = (page: Page) => page.getByRole("button", { name: "執行回測" }).click();
const select = (page: Page, name: string) => page.getByRole("combobox", { name, exact: true });
const region = (page: Page, name: string) => page.getByRole("region", { name });
const views = (page: Page) => page.evaluate(() => window.__backtest.port?.getMarkerViews() ?? []);
/** 那天有沒有在 K 線畫面裡。 */
const visible = (page: Page, date: string) =>
  page.evaluate((wanted) => window.__backtest.port?.getRows("visible").some((row) => row.bar.date === wanted) ?? false, date);

test("表單由積木目錄產生，前端先擋下不合法參數", async ({ page }) => {
  const { submitted } = await serve(page, [DONE]);
  await fill(page);
  await expect(page.getByLabel("快線根數")).toHaveValue("12");
  await page.getByLabel("快線根數").fill("30");
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText("快線根數須小於慢線根數");
  expect(submitted).toHaveLength(0);
  await select(page, "進場條件").selectOption("breakout");
  await expect(page.getByLabel("突破根數")).toHaveValue("20");
  await expect(page.getByLabel("快線根數")).toHaveCount(0);

  // 傍晚才公布的資料：當日盤後定價不能選
  const sameClose = select(page, "成交時點").getByRole("option", { name: /當日盤後定價/ });
  await expect(sameClose).toBeEnabled();
  await page.getByRole("button", { name: "加過濾條件" }).click();
  await select(page, "過濾條件").selectOption("inst_net_buy");
  await expect(sameClose).toBeDisabled();
  await expect(page.getByLabel("最低比例（%）")).toHaveValue("5");
});

test("投組設定：預設值跟著換，送出的內容符合契約", async ({ page }) => {
  const { submitted } = await serve(page, [DONE]);
  await fill(page);
  await page.getByLabel("宇宙").selectOption("mcap_top");
  await expect(page.getByLabel("期初資金（元）")).toHaveValue("10000000");
  await page.getByRole("button", { name: "加出場條件" }).click();
  await select(page, "出場條件").nth(1).selectOption("stop_loss");
  await page.getByLabel("幅度（%）").fill("8");
  await select(page, "漲跌停").selectOption("on");
  await submit(page);
  await expect(region(page, "每年盈利")).toBeVisible();
  expect(submitted[0]).toMatchObject({
    schema_version: 2,
    universe: { block: "mcap_top", params: { n: 100 } },
    ranking: { block: "momentum", params: { days: 60, order: "high" } },
    exits: [{ block: "signal_off", params: {} }, { block: "stop_loss", params: { pct: 0.08 } }],
    portfolio: { max_positions: 10 },
    execution: { price: "next_open", lot: 1000, price_limits: true },
    capital_twd: 10_000_000,
  });
});

test("新出場：一種出場兩個參數，百分比與倍數各自換算", async ({ page }) => {
  const { submitted } = await serve(page, [DONE]);
  await fill(page);
  for (const [i, name] of ["profit_lock", "atr_stop", "stale_exit"].entries()) {
    await page.getByRole("button", { name: "加出場條件" }).click();
    await select(page, "出場條件").nth(i + 1).selectOption(name);
  }
  await page.getByLabel("曾漲過（%）").fill("30");
  await page.getByLabel("倍數").fill("3");
  await submit(page);
  await expect.poll(() => submitted.length).toBe(1);
  expect(submitted[0]).toMatchObject({
    exits: [
      { block: "signal_off", params: {} },
      { block: "profit_lock", params: { pct: 0.3, trail: 0.12 } },
      { block: "atr_stop", params: { multiple: 3, days: 20 } },
      { block: "stale_exit", params: { days: 60, gain: 0.05 } },
    ],
  });
});

test("模擬漲跌停的結果：說明文字與統計", async ({ page }) => {
  const base = result();
  const limited = { ...base, conventions: { ...base.conventions, price_limits: true }, orders: { ...base.orders, unfilled_limit_up: 5, delayed_limit_down: 2 } };
  await serve(page, [job("done", { result: limited })]);
  await fill(page);
  await submit(page);
  await expect(page.getByText("已模擬漲跌停（漲停不買、跌停延後賣），未考慮單量")).toBeVisible();
  await expect(page.getByText("策略觸發就視為成交")).toHaveCount(0);
  const orders = region(page, "買賣單與成本");
  await expect(orders).toContainText("沒買成：漲停5 次");
  await expect(orders).toContainText("跌停延後賣出2 筆");
});

test("排隊、進度、取消", async ({ page }) => {
  const queued = job("queued", { queue_position: 2 });
  const running = job("running", { progress: { done: 1, total: 4, label: "計算訊號" } });
  const server = await serve(page, [queued, queued, queued, running, running, running, running, running, running, running, job("cancelled")]);
  await fill(page, "&poll=150");
  await submit(page);
  await expect(page.getByText("排隊中，前面還有 2 件")).toBeVisible();
  await expect(page.getByText("計算訊號（1／4）")).toBeVisible();
  await expect(page.getByRole("progressbar", { name: "進度" })).toHaveAttribute("value", "1");
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await expect(page.getByText("已取消。")).toBeVisible();
  expect(server.changes).toEqual(["POST cancel {}"]);
  await expect(page.getByRole("button", { name: "執行回測" })).toBeEnabled();
});

test("結果頁：數字列、曲線與回撤、逐年、逐月", async ({ page }) => {
  const { pageErrors } = await serve(page, [job("running"), DONE]);
  await fill(page);
  await submit(page);
  const tiles = page.locator(".bt-headline");
  for (const text of ["+123,400 元", "+12.34%", "+3.21%", "+2.16 個百分點", "7 單", "買 4、賣 3｜完整交易 3 筆", "66.67%", "大盤 +8.01%"]) {
    await expect(tiles).toContainText(text);
  }
  await page.getByText("全部指標與定義").click();
  await expect(page.getByRole("row", { name: /^獲利因子/ })).toContainText("1.80");
  await expect(page.getByRole("row", { name: /^逐筆勝率/ })).toHaveCount(0);

  const chart = page.getByRole("img", { name: /權益曲線/ });
  await expect(chart.locator("path.bt-curve")).toHaveCount(3);
  await expect(chart.locator("path.bt-line-drawdown")).toHaveCount(1);
  // 不只靠顏色：買進持有是點線，圖例也是
  await expect(chart.locator("path.bt-line-buy_and_hold")).not.toHaveCSS("stroke-dasharray", "none");
  await expect(page.locator(".bt-legend .bt-key-buy_and_hold")).toHaveCSS("border-top-style", "dotted");
  await chart.focus();
  await page.keyboard.press("ArrowLeft");
  await page.keyboard.press("ArrowLeft");
  const tooltip = page.locator(".bt-tooltip");
  await expect(tooltip).toContainText(day(-2));
  await expect(tooltip).toContainText("策略回撤");
  // 靠右的日期：提示框排在十字線左側、仍在右半邊
  const [tip, plot] = [await tooltip.boundingBox(), await chart.boundingBox()];
  expect(tip?.x).toBeGreaterThan((plot?.x ?? 0) + (plot?.width ?? 0) / 2);

  const yearly = region(page, "每年盈利");
  const years = new Set(PERIOD.map((b) => b.date.slice(0, 4))).size;
  await expect(yearly.locator("path.bt-fill-equity")).toHaveCount(years);
  await expect(yearly.locator("path.bt-fill-benchmark")).toHaveCount(years);
  await yearly.getByRole("img").hover({ position: { x: 90, y: 60 } });
  await expect(yearly.locator(".bt-tooltip")).toContainText(day(0).slice(0, 4));
  await expect(yearly.getByRole("row").nth(1)).toContainText("未滿一年");

  const monthly = region(page, "月報酬");
  await expect(monthly.getByRole("cell", { name: "-9.3%" }).first()).toHaveClass(/bt-heat-down-3/);
  await monthly.getByLabel("顯示").selectOption("benchmark");
  await expect(monthly.getByRole("cell", { name: "+1.0%" }).first()).toBeVisible();
  expect(pageErrors).toEqual([]);
});

test("進出場：點一檔看全部買賣點，點任一筆交易 K 線跳到那天", async ({ page }) => {
  const { pageErrors } = await serve(page, [DONE]);
  await fill(page);
  await submit(page);
  // 預設第一檔：三筆交易＝3 個買點＋2 個賣點（持倉中沒有賣點）
  await expect.poll(async () => (await views(page)).length).toBe(5);
  const first = await views(page);
  expect(first.map((m) => [m.date, m.kind, m.displayPrice, m.label])).toContainEqual([day(260), "exit", TRADES[2]?.exit_price, expect.stringMatching(/^賣 .*｜\+25\.00%｜反向訊號$/)]);
  expect(await page.evaluate(() => window.__backtest.port?.getBars().at(-1)?.date)).toBe(day(-1));

  const chart = region(page, "進出場");
  const list = chart.getByRole("list", { name: "各檔損益" });
  await expect(list.getByRole("button", { name: /2317 鴻海/ })).toContainText("-10,500 元");
  await list.getByRole("button", { name: /2317 鴻海/ }).click();
  await expect.poll(async () => (await views(page)).map((m) => m.date)).toEqual([day(80), day(120)]);
  // 沒有指定日期時看最近一筆
  await expect.poll(() => visible(page, day(120))).toBe(true);

  const [entry, last] = [day(20), day(550)];
  const rows = region(page, "交易明細");
  await rows.getByRole("button", { name: `在 K 線看 2330 ${entry} 的交易` }).click();
  await expect(list.getByRole("button", { name: /2330/ })).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => visible(page, entry)).toBe(true);
  await expect(page.locator(".bt-kline")).toBeInViewport();
  await chart.getByRole("button", { name: last }).click();
  await expect.poll(() => visible(page, last)).toBe(true);
  expect(await visible(page, entry)).toBe(false);
  expect(pageErrors).toEqual([]);
});

test("交易明細：篩選、排序、下載 CSV", async ({ page }) => {
  await serve(page, [DONE]);
  await fill(page);
  await submit(page);
  const trades = region(page, "交易明細");
  const rows = trades.locator("tbody tr");
  await expect(rows).toHaveCount(4);
  await trades.getByRole("button", { name: "報酬率" }).click();
  await expect(rows.first()).toContainText("2317");
  await expect(trades.getByRole("columnheader", { name: "報酬率" })).toHaveAttribute("aria-sort", "ascending");
  await trades.getByLabel("出場原因").selectOption("stop_loss");
  await expect(rows).toHaveCount(1);
  const download = page.waitForEvent("download");
  await trades.getByRole("button", { name: "下載 CSV（1 筆）" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^回測交易_.*\.csv$/);
  const text = readFileSync(await file.path(), "utf-8");
  expect(text.split("\r\n")).toHaveLength(3);
  expect(text).toContain("2317,鴻海,已出場");
  await trades.getByLabel("標的").fill("9999");
  await expect(trades.getByText("沒有符合條件的交易")).toBeVisible();
});

test("沒買成的次數、費率、限制與資料異常", async ({ page }) => {
  await serve(page, [DONE]);
  await fill(page);
  await submit(page);
  const costs = region(page, "買賣單與成本");
  for (const text of ["12 次", "7 次", "0.1425%", "20 元", "0.3%", "停損"]) await expect(costs).toContainText(text);
  await expect(region(page, "資料異常")).toContainText("其中 1 筆發生在持有期間");
  await page.getByRole("button", { name: "看完整的 1 條限制" }).click();
  await expect(region(page, "限制事項")).toBeInViewport();
});

test("大盤從缺、沒有復權事件時明講", async ({ page }) => {
  await serve(page, [job("done", { result: result({ benchmark: false, adjusted: false }) })]);
  await fill(page, "&theme=dark");
  await submit(page);
  await expect(page.getByText("無法判斷是否勝過大盤")).toBeVisible();
  await expect(page.locator("path.bt-line-benchmark, path.bt-fill-benchmark")).toHaveCount(0);
  await expect(page.locator(".bt-result")).toContainText("未含息");
  await expect(page.locator(".bt-result")).not.toContainText("復權含息");
  await expect(page.locator(".bt-root")).toHaveAttribute("data-theme", "dark");
});

test("伺服器的 422 顯示在欄位；失敗的工作顯示原因", async ({ page }) => {
  await serve(page, [], { status: 422, detail: [{ loc: ["body", "period", "start"], msg: "起始日早於成本表起日", type: "value_error" }] });
  await fill(page);
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText("起始日早於成本表起日");
  await expect(page.getByLabel("起始日")).toHaveAttribute("aria-invalid", "true");

  await page.unrouteAll();
  await serve(page, [job("failed", { error: { error_type: "no_data", message: "這段期間沒有資料" } })]);
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText("沒有完成：這段期間沒有資料");
});

test("歷史紀錄：開啟、釘選、改名、刪除；舊版只帶入設定", async ({ page }) => {
  const spec = contract<Job>("examples/api/backtest_job/valid_done.json").spec;
  const server = await serve(page, [{ ...DONE, spec }]);
  const base = { ...(contract<{ items: Server["history"] }>("examples/api/backtest_list/valid_one.json").items[0] as Server["history"][number]), pinned: false };
  const legacy = "55555555-5555-4555-8555-555555555555";
  server.history = [base, { ...base, job_id: legacy, label: "2317｜RSI 區間 14/30/70", legacy: true, summary: null }];
  await fill(page);
  await page.getByRole("button", { name: "歷史紀錄" }).click();
  const history = region(page, "歷史紀錄");
  const row = history.getByRole("row", { name: /EMA 交叉/ });
  await expect(row).toContainText("+41,200 元");
  await row.getByRole("button", { name: "釘選" }).click();
  await expect(row.getByRole("button", { name: "取消釘選" })).toBeVisible();
  await row.getByRole("button", { name: "改名" }).click();
  await history.getByLabel("名稱").fill("核心策略");
  await history.getByRole("button", { name: "儲存" }).click();
  await expect(history.getByText("核心策略")).toBeVisible();
  expect(server.changes).toEqual(['PATCH {"pinned":true}', 'PATCH {"name":"核心策略"}']);

  const old = history.getByRole("row", { name: /RSI 區間/ });
  await expect(old).toContainText("舊版");
  await old.getByRole("button", { name: "刪除" }).click();
  expect(server.changes).toHaveLength(2);
  await old.getByRole("button", { name: "確定刪除" }).click();
  await expect(old).toHaveCount(0);

  await row.getByRole("button", { name: "開啟" }).click();
  await expect(page.locator(".bt-headline")).toBeVisible();
  await expect(page.getByLabel("起始日")).toHaveValue((spec as { period: { start: string } }).period.start);
});

test("舊版紀錄：帶入設定，不顯示結果", async ({ page }) => {
  const legacy = { ...contract<Job>("examples/api/backtest_job/valid_legacy.json"), job_id: JOB_ID };
  const server = await serve(page, [legacy]);
  server.history = [{ ...(contract<{ items: Server["history"] }>("examples/api/backtest_list/valid_one.json").items[0] as Server["history"][number]), legacy: true, summary: null }];
  await fill(page);
  await page.getByRole("button", { name: "歷史紀錄" }).click();
  await page.getByRole("button", { name: "載入設定" }).click();
  await expect(page.getByText("已帶入舊版紀錄的設定")).toBeVisible();
  await expect(page.getByLabel("起始日")).toHaveValue("2016-01-04");
  await expect(page.locator(".bt-headline")).toHaveCount(0);
});

for (const theme of ["light", "dark"]) {
  test(`窄螢幕（${theme}）：整頁不橫向溢出，提示框留在畫面內`, async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 });
    await serve(page, [DONE]);
    await fill(page, `&theme=${theme}`);
    await submit(page);
    const chart = page.getByRole("img", { name: /權益曲線/ });
    await page.getByText("資料表（每月最後交易日）").click();
    await page.getByText("全部指標與定義").click();
    await chart.scrollIntoViewIfNeeded();
    const box = await chart.boundingBox();
    if (!box) throw new Error("圖表沒有版面");
    expect(box.x + box.width).toBeLessThanOrEqual(360);
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    for (const at of [0.25, 0.45, 0.5, 0.55, 0.95]) {
      await page.mouse.move(box.x + box.width * at, box.y + 40);
      const tip = await page.locator(".bt-tooltip").boundingBox();
      expect(tip?.x, `指標在 ${at}`).toBeGreaterThanOrEqual(0);
      expect((tip?.x ?? 0) + (tip?.width ?? 0), `指標在 ${at}`).toBeLessThanOrEqual(360);
      expect(await overflow(), `指標在 ${at}`).toBeLessThanOrEqual(0);
    }
  });
}
