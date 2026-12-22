/**
 * 載入效能（設計文件 §7）：冷啟動到 K 線可見、熱切換（IndexedDB 命中）、冷切換。
 * API 以 page.route 攔截、靜態檔走本機 preview：沒有真實伺服器與區網延遲，數字只代表前端在這台機器上的耗時。
 */
import { expect, test, type Page } from "@playwright/test";

import { PORT } from "../vite.config";
import { synthetic } from "../chart_mock";
import { mockShell, waitForChart } from "./shell_mock";

/** 約 18 年日K；tail 約兩年。 */
const SYMBOLS = ["2330", "2317", "2303", "2454"];
const data = () => SYMBOLS.map((symbol) => synthetic(symbol, 4500, 475));

const median = (values: number[]) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)] as number;
const print = (label: string, values: number[]) =>
  process.stdout.write(
    `  [perf] ${label}：中位數 ${median(values).toFixed(0)} ms（${values.map((v) => v.toFixed(0)).join("、")}）\n`,
  );

/** 最後一次切換到第一次畫出該標的之間的毫秒數。 */
const switchTime = (page: Page, symbol: string) =>
  page
    .waitForFunction((wanted) => {
      const marks = performance.getEntriesByType("mark") as PerformanceMark[];
      const start = marks.filter((m) => m.name === "kstock:switch" && m.detail === wanted).at(-1);
      const done = start && marks.find((m) => m.name === "kstock:chart" && m.detail === wanted && m.startTime >= start.startTime);
      return done && start ? done.startTime - start.startTime : null;
    }, symbol)
    .then((handle) => handle.jsonValue() as Promise<number>);

async function pick(page: Page, symbol: string): Promise<number> {
  await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).fill(symbol);
  await expect(page.getByRole("option").first()).toContainText(symbol);
  await page.keyboard.press("Enter");
  const elapsed = await switchTime(page, symbol);
  await waitForChart(page, symbol);
  return elapsed;
}

test("冷啟動、熱切換、冷切換", async ({ browser }) => {
  const cold: number[] = [];
  const coldSwitch: number[] = [];
  const hot: number[] = [];
  for (let run = 0; run < 5; run++) {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
    const page = await context.newPage();
    await mockShell(page, data());
    await page.goto(`http://127.0.0.1:${PORT}/`);
    const mark = await page.waitForFunction(() => performance.getEntriesByName("kstock:chart")[0]?.startTime);
    cold.push((await mark.jsonValue()) as number);
    await waitForChart(page, "2330");
    for (const symbol of SYMBOLS.slice(1)) coldSwitch.push(await pick(page, symbol));
    for (const symbol of SYMBOLS.slice(0, 3)) hot.push(await pick(page, symbol));
    await context.close();
  }
  print("冷啟動到 K 線可見（預算 1000）", cold);
  print("冷切換（預算 300）", coldSwitch);
  print("熱切換（預算 150）", hot);
  expect(median(cold)).toBeLessThanOrEqual(1000);
  expect(median(coldSwitch)).toBeLessThanOrEqual(300);
  expect(median(hot)).toBeLessThanOrEqual(150);
});
