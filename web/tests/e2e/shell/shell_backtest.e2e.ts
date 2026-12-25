/** 回測頁掛在殼層裡：按需下載、送出、切頁保留結果、不影響主圖。 */
import { readFileSync, readdirSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { area, mockShell, openShell } from "./shell_mock";

const EXAMPLES = new URL("../../../../contracts/examples/api/", import.meta.url);
const example = (folder: string, prefix: string) => {
  const name = readdirSync(new URL(`${folder}/`, EXAMPLES)).find((file) => file.startsWith(prefix)) as string;
  return JSON.parse(readFileSync(new URL(`${folder}/${name}`, EXAMPLES), "utf-8")) as Record<string, unknown>;
};

test("回測頁：第一次開啟才下載、切頁後結果還在、主圖不卸載", async ({ page }) => {
  const mock = await mockShell(page);
  const result = { ...example("backtest_result_v1", "valid_"), symbol: "2330" };
  const job = { job_id: "44444444-4444-4444-8444-444444444444", state: "queued" };
  await page.route("**/api/v2/strategies", (route) => route.fulfill({ json: example("strategies_v1", "valid_") }));
  let submitted: Record<string, unknown> = {};
  await page.route("**/api/v2/backtests", (route) => {
    submitted = route.request().postDataJSON() as Record<string, unknown>;
    return route.fulfill({ status: 202, json: { ...job, spec: submitted } });
  });
  await page.route("**/api/v2/backtests/*", (route) =>
    route.fulfill({ json: { ...job, state: "done", spec: submitted, result } }),
  );
  const scripts: string[] = [];
  page.on("request", (request) => request.resourceType() === "script" && scripts.push(request.url()));

  await openShell(page);
  const before = scripts.length;
  const canvases = await area(page).locator("canvas").count();
  await page.getByRole("link", { name: "回測" }).click();
  const submit = page.getByRole("button", { name: /執行|送出|開始/ });
  await expect(submit).toBeVisible();
  expect(scripts.length).toBeGreaterThan(before);
  await expect(area(page)).toBeHidden();

  await page.getByLabel("起始日").fill("2016-01-04");
  await page.getByLabel("結束日").fill("2026-12-18");
  await submit.click();
  await expect(page.getByRole("region", { name: "績效" })).toBeVisible();
  expect(submitted.symbol).toBe("2330");
  const kline = page.getByRole("region", { name: "K 線進出場" });
  await expect(kline.locator("canvas").first()).toBeVisible();

  await page.getByRole("link", { name: "系統", exact: true }).click();
  await expect(page.getByRole("region", { name: "績效" })).toBeHidden();
  await page.getByRole("link", { name: "回測" }).click();
  await expect(page.getByRole("region", { name: "績效" })).toBeVisible();

  await page.getByRole("link", { name: "看盤" }).click();
  await expect(area(page)).toBeVisible();
  expect(await area(page).locator("canvas").count()).toBe(canvases);
  expect(mock.pageErrors).toEqual([]);
});
