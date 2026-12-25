/** 參數最佳化分頁：選參數、送出契約、進度、結果、用一組參數回測、從歷史紀錄開啟。 */
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../chart_mock";
import { contract, DATA, day, job, optimized, result, serveBacktest, type Job, type Server } from "./backtest_mock";

const SPEC = contract<Job["spec"]>("examples/optimize_spec/valid_grid.json");
const FINISHED = job("done", { kind: "optimization", spec: SPEC, result: optimized() });

async function open(page: Page, replies: Job[], postError?: { status: number; detail: unknown }, query = ""): Promise<Server> {
  await mockApi(page, DATA);
  const server = await serveBacktest(page, replies, postError);
  await page.goto(`/backtest-demo.html?symbol=2330&poll=20${query}`);
  await page.getByRole("button", { name: "參數最佳化" }).click();
  await page.getByLabel("起始日").fill(day(0));
  await page.getByLabel("結束日").fill(day(-1));
  return server;
}

const start = (page: Page) => page.getByRole("button", { name: "開始最佳化" }).click();
const region = (page: Page, name: string) => page.getByRole("region", { name });

async function addAxis(page: Page, title: string, from: string, to: string, step: string): Promise<void> {
  await page.getByLabel("可搜尋的參數").selectOption({ label: title });
  await page.getByRole("button", { name: "加入搜尋" }).click();
  const group = page.getByRole("group", { name: title });
  await group.getByLabel("起點").fill(from);
  await group.getByLabel("終點").fill(to);
  await group.getByLabel("間距").fill(step);
}

test("選參數、看組合數、送出；進度與取消後保留的部分", async ({ page }) => {
  const running = job("running", { kind: "optimization", spec: SPEC, progress: { done: 4, total: 12, label: "逐組回測" } });
  const partial = job("cancelled", { kind: "optimization", spec: SPEC, result: optimized({ partial: true, completed: 6 }) });
  const server = await open(page, [running, running, partial]);
  await start(page);
  await expect(page.getByRole("alert")).toContainText("至少要搜尋一個參數");
  await addAxis(page, "進場「EMA 交叉」：快線根數", "5", "20", "5");
  await addAxis(page, "進場「EMA 交叉」：慢線根數", "40", "80", "20");
  await expect(page.getByText("共 12 組。")).toBeVisible();
  await start(page);
  await expect(page.getByRole("article", { name: "最佳化結果" })).toContainText("中途取消");
  await expect(page.getByText("以下是取消前已完成的部分")).toBeVisible();
  expect(server.optimizations).toHaveLength(1);
  expect(server.optimizations[0]).toMatchObject({
    base: { universe: { block: "symbols", params: { symbols: ["2330"] } } },
    space: [
      { path: "entry.fast", values: [5, 10, 15, 20] },
      { path: "entry.slow", values: [40, 60, 80] },
    ],
    objective: "sharpe",
  });
});

test("結果：樣本外在前、警告、對照、熱圖、排行；用一組參數回測", async ({ page }) => {
  const server = await open(page, [FINISHED, job("done", { result: result() })]);
  await addAxis(page, "進場「EMA 交叉」：快線根數", "5", "20", "5");
  await start(page);
  const article = page.getByRole("article", { name: "最佳化結果" });
  await expect(article.locator(".bt-headline > div").first()).toContainText("保留期年化（樣本外）+4.00%");
  await expect(article.getByRole("list", { name: "注意" })).toContainText("折減後 Sharpe 沒有通過");
  await expect(article.getByRole("list", { name: "注意" })).toContainText("第 2 次查看同一段保留期");
  await expect(region(page, "樣本內外對照").getByRole("row", { name: /^Sharpe/ })).toHaveText("Sharpe0.400.901.20");
  await expect(region(page, "滾動驗證").getByRole("img")).toBeVisible();

  const heatmap = region(page, "參數熱圖");
  await expect(heatmap.locator("tbody tr")).toHaveCount(3);
  await expect(heatmap.locator(".bt-best")).toHaveText("1.20");
  await expect(heatmap.locator(".bt-best")).toHaveAttribute("title", /相鄰中位數 0\.\d\d；最佳組合/);
  await heatmap.getByLabel("橫軸").selectOption({ label: "進場「EMA 交叉」：慢線根數" });
  await expect(heatmap.locator("tbody tr")).toHaveCount(4);
  await heatmap.getByLabel("顯示").selectOption({ label: "相鄰格的中位數" });
  await expect(heatmap.locator(".bt-best")).not.toHaveText("1.20");

  const ranking = region(page, "組合排行");
  await expect(ranking.locator("tbody tr")).toHaveCount(12);
  await expect(ranking.locator("tbody tr").last()).toContainText("不合條件");
  const download = page.waitForEvent("download");
  await ranking.getByRole("button", { name: /下載 CSV/ }).click();
  expect((await download).suggestedFilename()).toBe("optimization_trials.csv");

  await ranking.getByRole("button", { name: "用第 2 名的參數回測" }).click();
  await expect(region(page, "每年盈利")).toBeVisible();
  const second = optimized().trials[1]?.params as Record<string, number>;
  expect(server.submitted[0]?.entry.params).toEqual({ fast: second["entry.fast"], slow: second["entry.slow"] });
  await page.getByText("策略設定", { exact: true }).click();
  await expect(page.getByRole("spinbutton", { name: "快線根數" })).toHaveValue(String(second["entry.fast"]));
});

test("伺服器的 422 顯示在對應的參數", async ({ page }) => {
  await open(page, [], { status: 422, detail: [{ loc: ["body", "space", 0, "values", 1], msg: "快線根數必須小於 250", type: "value_error" }] });
  await addAxis(page, "進場「EMA 交叉」：快線根數", "5", "20", "5");
  await start(page);
  await expect(page.getByRole("group", { name: "進場「EMA 交叉」：快線根數" }).getByRole("alert")).toHaveText("快線根數必須小於 250");
});

test("從歷史紀錄開啟最佳化：帶回設定與結果", async ({ page }) => {
  const server = await open(page, [FINISHED]);
  const item = contract<{ items: Server["history"] }>("examples/api/backtest_list/valid_one.json").items[0] as Server["history"][number];
  server.history = [{ ...item, kind: "optimization" }];
  await page.getByRole("button", { name: "歷史紀錄" }).click();
  await page.getByRole("button", { name: "開啟" }).click();
  await expect(page.getByRole("article", { name: "最佳化結果" })).toBeVisible();
  await page.getByText("最佳化設定").click();
  await expect(page.getByRole("group", { name: "進場「EMA 交叉」：慢線根數" }).getByLabel("終點")).toHaveValue("60");
  await expect(page.getByLabel("最大回撤上限（%，可留空）")).toHaveValue("40");
});

for (const theme of ["light", "dark"]) {
  test(`窄螢幕（${theme}）：表單與結果都不橫向溢出`, async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 });
    await open(page, [FINISHED], undefined, `&theme=${theme}`);
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await addAxis(page, "進場「EMA 交叉」：快線根數", "5", "20", "5");
    expect(await overflow()).toBeLessThanOrEqual(0);
    await start(page);
    await expect(region(page, "組合排行")).toBeVisible();
    expect(await overflow()).toBeLessThanOrEqual(0);
  });
}
