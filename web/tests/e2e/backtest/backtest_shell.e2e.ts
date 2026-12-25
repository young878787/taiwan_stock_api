/** 回測頁與量化研究頁掛在殼層裡：按需下載、送出、切頁保留結果、不影響主圖。 */
import { expect, test } from "@playwright/test";

import { area, mockShell, openShell, switchTo } from "../shell/shell_mock";
import { CATALOG, job, result, serveBacktest } from "./backtest_mock";

test("回測頁：第一次開啟才下載、切頁後結果還在、主圖不卸載", async ({ page }) => {
  const mock = await mockShell(page);
  const { submitted } = await serveBacktest(page, [job("done", { result: result() })]);
  const scripts: string[] = [];
  page.on("request", (request) => request.resourceType() === "script" && scripts.push(request.url()));

  await openShell(page);
  const before = scripts.length;
  const canvases = await area(page).locator("canvas").count();
  await page.getByRole("link", { name: "回測", exact: true }).click();
  const submit = page.getByRole("button", { name: "執行回測" });
  await expect(submit).toBeVisible();
  expect(scripts.length).toBeGreaterThan(before);
  await expect(area(page)).toBeHidden();
  await expect(page).toHaveTitle("回測 - kstock");

  await submit.click();
  const inspect = page.getByRole("region", { name: "進出場" });
  await expect(inspect.locator("canvas").first()).toBeVisible();
  expect(submitted[0]?.universe).toEqual({ block: "symbols", params: { symbols: ["2330"] } });

  await page.getByRole("link", { name: "系統", exact: true }).click();
  await expect(inspect).toBeHidden();
  await page.getByRole("link", { name: "回測", exact: true }).click();
  await expect(inspect).toBeVisible();

  await page.getByRole("link", { name: "看盤" }).click();
  await expect(area(page)).toBeVisible();
  expect(await area(page).locator("canvas").count()).toBe(canvases);
  expect(mock.pageErrors).toEqual([]);
});

test("回測表單帶入目前標的與近 5 年；改過的欄位不再跟著變", async ({ page }) => {
  await mockShell(page);
  await page.route("**/api/v2/strategies", (route) => route.fulfill({ json: CATALOG }));
  await openShell(page);
  const goto = (name: string) => page.getByRole("link", { name, exact: true }).click();
  await goto("回測");
  const [code, start, end] = [page.getByLabel(/^代碼/), page.getByLabel("起始日"), page.getByLabel("結束日")];
  await expect(code).toHaveValue("2330");
  const last = await end.inputValue();
  expect(last).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  await expect(start).toHaveValue(`${Number(last.slice(0, 4)) - 5}${last.slice(4)}`);

  await goto("看盤");
  await switchTo(page, "2317", "2317");
  await goto("回測");
  await expect(code).toHaveValue("2317");
  await code.fill("2303");
  await goto("看盤");
  await switchTo(page, "2330", "2330");
  await goto("回測");
  await expect(code).toHaveValue("2303");
});

const REPORT = `# 因子回測報告

| 投組 | 年化 |
|---|---|
| A | +6.7% |

<img src=x onerror="window.__xss = 1">
[連結](javascript:alert(1))
`;

test("量化研究是獨立入口：報告唯讀，HTML 與連結只是文字", async ({ page }) => {
  await mockShell(page);
  const reports = "**/api/v2/research/reports";
  await page.route(reports, (route) =>
    route.fulfill({ json: { reports: [{ name: "backtest_report.md", title: "因子回測報告", kind: "backtest_report", updated_at: "2026-09-12T21:57:15+08:00", trades: [] }] } }),
  );
  await page.route(`${reports}/backtest_report.md`, (route) => route.fulfill({ json: { name: "backtest_report.md", markdown: REPORT, trades: ["trades_a.csv"] } }));
  await page.route(`${reports}/backtest_report.md/trades/trades_a.csv`, (route) => route.fulfill({ body: "symbol,status\n2330,closed\n", contentType: "text/csv" }));
  await openShell(page);
  await page.getByRole("link", { name: "量化研究" }).click();
  await expect(page).toHaveTitle("量化研究 - kstock");
  await expect(page.getByText("數字不能直接比較")).toBeVisible();
  await page.getByRole("button", { name: "因子回測報告" }).click();
  const article = page.getByRole("article", { name: "backtest_report.md" });
  await expect(article.getByRole("cell", { name: "+6.7%" })).toBeVisible();
  await expect(article).toContainText('<img src=x onerror="window.__xss = 1">');
  await expect(article.locator("img, a, script")).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { __xss?: number }).__xss)).toBeUndefined();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "下載 trades_a.csv" }).click();
  expect((await download).suggestedFilename()).toBe("trades_a.csv");
});
