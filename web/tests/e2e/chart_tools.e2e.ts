/** 九種繪圖工具：建立、存檔符合契約、選取與刪除、部位試算。 */
import { spawnSync } from "node:child_process";
import { expect, test } from "@playwright/test";

import type { DrawingSet } from "../../src/data";
import { bars, clickChart, mockApi, openChart, REPO, synthetic, views, waitForSave } from "./chart_mock";

/** 以 jsonschema（repo 的 dev 依賴）驗證存檔本體，含格式檢查。 */
function schemaErrors(body: DrawingSet): string {
  const script = [
    "import json, sys",
    "from jsonschema import Draft202012Validator, FormatChecker",
    "schema = json.load(open('contracts/drawing.schema.json'))",
    "validator = Draft202012Validator(schema, format_checker=FormatChecker())",
    "print('\\n'.join(e.json_path + ' ' + e.message for e in validator.iter_errors(json.load(sys.stdin))), end='')",
  ].join("\n");
  const run = spawnSync("uv", ["run", "python", "-c", script], {
    cwd: REPO,
    input: JSON.stringify(body),
    encoding: "utf-8",
    timeout: 30_000,
  });
  if (run.status !== 0) throw new Error(`契約驗證沒有執行成功：${run.stderr}`);
  return run.stdout;
}

const TOOLS: { label: string; tool: string; points: [number, number][] }[] = [
  { label: "趨勢線", tool: "trend_line", points: [[200, 90], [320, 130]] },
  { label: "水平線", tool: "horizontal_line", points: [[360, 300]] },
  { label: "射線", tool: "ray", points: [[400, 120], [460, 110]] },
  { label: "平行通道", tool: "parallel_channel", points: [[220, 200], [330, 180], [260, 250]] },
  { label: "費波那契", tool: "fib_retracement", points: [[500, 80], [600, 260]] },
  { label: "矩形", tool: "rectangle", points: [[640, 100], [720, 170]] },
  { label: "文字", tool: "text", points: [[760, 90]] },
  { label: "多單規劃", tool: "long_position", points: [[780, 220]] },
  { label: "空單規劃", tool: "short_position", points: [[1040, 180]] },
];

test("9 種工具都能建立，存檔符合 drawing.schema.json", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");

  for (const { label, tool, points } of TOOLS) {
    await page.getByRole("button", { name: label, exact: true }).click();
    expect(await page.evaluate(() => window.__demo.port.activeTool())).toBe(tool);
    for (const [x, y] of points) await clickChart(page, x, y);
    expect(await page.evaluate(() => window.__demo.port.activeTool()), `${label} 應已完成`).toBeNull();
  }

  const saved = await waitForSave(mock, (s) => s.items.length === TOOLS.length);
  expect(saved.items.map((i) => i.tool)).toEqual(TOOLS.map((t) => t.tool));
  // 部位點一下就成立，停利、停損的錨點由程式補上
  expect(saved.items.map((i) => i.points.length)).toEqual(TOOLS.map((t) => (t.tool.endsWith("position") ? 3 : t.points.length)));
  expect(schemaErrors(saved)).toBe("");
  await page.screenshot({ path: "test-results/chart-tools.png" });
  expect(saved.items.find((i) => i.tool === "text")?.text).toBe("備註");
  expect(saved.items.find((i) => i.tool === "fib_retracement")?.params?.levels).toContain(0.618);

  // 部位規劃：停利、停損同一天；價格是合法檔位（本樣本價位在 50～100 → 0.1，100 以上 → 0.5）
  const series = await bars(page);
  const dates = new Set(series.map((b) => b.date));
  for (const item of saved.items.filter((i) => i.tool.endsWith("position"))) {
    expect(item.params).toEqual({ qty_lots: 1 });
    expect(item.points[1]?.time).toBe(item.points[2]?.time);
    for (const point of item.points) {
      // 右緣可以落在最後一根之後
      expect(dates.has(point.time) || point.time > (series.at(-1)?.date as string)).toBe(true);
      const tick = point.price_raw >= 100 ? 0.5 : point.price_raw >= 50 ? 0.1 : 0.05;
      expect(Math.abs(point.price_raw / tick - Math.round(point.price_raw / tick))).toBeLessThan(1e-6);
    }
    const summary = await page.evaluate((id) => window.__demo.port.getPositionSummary(id), item.id);
    expect(summary).toMatchObject({ qtyLots: 1, shares: 1000, problem: null });
    expect(summary?.riskReward).toBeGreaterThan(0);
  }

  // 點線條選取 → 刪除按鈕；Delete 之外的途徑（右鍵）不得刪除
  const horizontal = (await views(page)).find((v) => v.tool === "horizontal_line")?.anchors[0];
  await clickChart(page, 120, horizontal?.y ?? 0);
  await expect.poll(() => page.evaluate(() => window.__demo.port.selectedDrawing())).toBe(saved.items[1]?.id);
  const box = await page.locator(".chart").boundingBox();
  await page.mouse.click((box?.x ?? 0) + 120, (box?.y ?? 0) + (horizontal?.y ?? 0), { button: "right" });
  expect(await views(page)).toHaveLength(TOOLS.length);
  await page.getByRole("button", { name: "刪除" }).click();
  const remaining = await waitForSave(mock, (s) => s.items.length === TOOLS.length - 1);
  expect(remaining.items.map((i) => i.tool)).not.toContain("horizontal_line");

  // 修改樣式、鎖定與隱藏後仍符合契約
  const [first] = remaining.items;
  await page.evaluate((id) => {
    window.__demo.port.updateDrawing(id, { style: { color: "#ff0000", width: 2, dash: "dotted" }, locked: true, visible: false });
  }, first?.id as string);
  const patched = await waitForSave(mock, (s) => s.items[0]?.locked === true);
  expect(schemaErrors(patched)).toBe("");

  // 取消繪圖不留下任何線條
  await page.getByRole("button", { name: "趨勢線" }).click();
  await clickChart(page, 300, 300);
  await page.evaluate(() => window.__demo.port.cancelDrawing());
  expect(await views(page)).toHaveLength(TOOLS.length - 1);
  expect(await page.evaluate(() => window.__demo.errors)).toEqual([]);
  expect(mock.pageErrors).toEqual([]);
});

test("指標：十字線回報 web/src/indicators 的值；參數不合法只發錯誤", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 300, 250)]);
  await openChart(page, "2330");
  await page.evaluate(() => {
    window.__demo.port.setIndicators([
      { id: "sma", params: { n: 5 } },
      { id: "sma", params: { n: 10 } },
      { id: "ema" },
      { id: "boll" },
      { id: "vol_ma" },
      { id: "macd" },
      { id: "rsi" },
      { id: "kd" },
      { id: "sma", params: { n: 0 } },
      { id: "ema", visible: false },
    ]);
  });
  await clickChart(page, 700, 200);
  await expect.poll(() => page.evaluate(() => window.__demo.crosshair?.indicators.length ?? 0)).toBe(8);
  const info = await page.evaluate(() => window.__demo.crosshair);
  const series = await bars(page);
  const index = series.findIndex((b) => b.date === info?.bar.date);
  const mean = (n: number, pick: (b: (typeof series)[number]) => number) =>
    series.slice(index - n + 1, index + 1).reduce((sum, b) => sum + pick(b), 0) / n;
  expect(info?.indicators[0]?.values.value).toBeCloseTo(mean(5, (b) => b.close), 9);
  expect(info?.indicators[1]?.values.value).toBeCloseTo(mean(10, (b) => b.close), 9);
  // 量均線以股為單位回報（畫面換算張）
  expect(info?.indicators.find((i) => i.id === "vol_ma")?.values.ma_short).toBeCloseTo(mean(5, (b) => b.volumeShares), 3);

  const errors = await page.evaluate(() => window.__demo.errors);
  expect(errors.map((e) => e.code)).toEqual(["indicator"]);

  // 改參數後數值跟著變
  await page.evaluate(() => window.__demo.port.setIndicators([{ id: "sma", params: { n: 30 } }]));
  await clickChart(page, 702, 200);
  await expect.poll(() => page.evaluate(() => window.__demo.crosshair?.indicators.length ?? 0)).toBe(1);
  const next = await page.evaluate(() => window.__demo.crosshair);
  const at = series.findIndex((b) => b.date === next?.bar.date);
  const expected = series.slice(at - 29, at + 1).reduce((sum, b) => sum + b.close, 0) / 30;
  expect(next?.indicators[0]?.values.value).toBeCloseTo(expected, 9);
  await page.screenshot({ path: "test-results/chart-indicators.png" });
  expect(mock.pageErrors).toEqual([]);
});

test("月圖畫線、換主題、改尺寸、卸載再掛載，線條都留在原處", async ({ page }) => {
  const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  await page.getByLabel("週期").selectOption("1mo");
  const months = await bars(page);
  expect(new Set(months.map((b) => b.date.slice(0, 7))).size).toBe(months.length);

  await page.getByRole("button", { name: "趨勢線" }).click();
  await clickChart(page, 1000, 150);
  const view = await page.evaluate(() => window.__demo.port.getViewport());
  await clickChart(page, (view?.lastBarX ?? 0) + (view?.barWidth ?? 0), 250);
  const saved = await waitForSave(mock, (s) => s.items.length === 1);
  // 第一點落在月 K（日期＝該月最後交易日）；第二點點在最後一根右側的未來月份＝該月最後平日
  const [first, second] = saved.items[0]?.points ?? [];
  expect(months.map((m) => m.date)).toContain(first?.time);
  expect(months.at(-1)?.date).toBe("2008-04-18");
  expect(second?.time).toBe("2008-05-30");

  await page.getByLabel("週期").selectOption("1d");
  const daily = await views(page);
  expect(daily[0]?.anchors.map((a) => a.time)).toEqual(saved.items[0]?.points.map((p) => p.time));
  const series = await bars(page);
  const [onBar, ahead] = daily[0]?.anchors ?? [];
  expect(series[onBar?.barIndex ?? -1]?.date).toBe(onBar?.time);
  expect(ahead?.barIndex).toBeGreaterThanOrEqual(series.length);

  await page.evaluate(() => window.__demo.port.setTheme("dark"));
  expect((await views(page))[0]?.anchors).toEqual(daily[0]?.anchors);
  // 畫布是透明的：底色要跟著主題，否則淺色文字落在白底上
  await expect(page.locator(".chart")).toHaveCSS("background-color", "rgb(20, 22, 29)");
  await page.screenshot({ path: "test-results/chart-dark.png" });

  const wide = await page.evaluate(() => window.__demo.port.getViewport());
  await page.setViewportSize({ width: 900, height: 600 });
  await page.evaluate(() => window.__demo.port.resize());
  const narrow = await page.evaluate(() => window.__demo.port.getViewport());
  expect(narrow?.lastBarX).toBeLessThan((wide?.lastBarX ?? 0) - 200);

  const remounted = await page.evaluate(() => {
    const { port } = window.__demo;
    port.unmount();
    const detached = { views: port.getDrawingViews().length, items: port.getDrawings()?.items.length };
    port.mount(document.querySelector<HTMLElement>(".chart") as HTMLElement);
    return { detached, views: port.getDrawingViews(), viewport: port.getViewport() };
  });
  expect(remounted.detached).toEqual({ views: 0, items: 1 });
  expect(remounted.viewport).not.toBeNull();
  expect(remounted.views[0]?.anchors.map((a) => a.barIndex)).toEqual(daily[0]?.anchors.map((a) => a.barIndex));

  // setDrawings：整組取代且不回寫；別的標的的線條拒收
  await page.waitForTimeout(400);
  const puts = mock.saves.length;
  const result = await page.evaluate(() => {
    const { port } = window.__demo;
    const current = port.getDrawings();
    if (!current) throw new Error("沒有序列");
    port.setDrawings({ ...current, symbol: "9999", items: [] });
    const rejected = port.getDrawings()?.items.length;
    port.setDrawings({ ...current, items: [] });
    return { rejected, cleared: port.getDrawingViews().length, errors: window.__demo.errors.map((e) => e.code) };
  });
  expect(result).toEqual({ rejected: 1, cleared: 0, errors: ["drawing"] });
  await page.waitForTimeout(400);
  expect(mock.saves).toHaveLength(puts);
  expect(mock.pageErrors).toEqual([]);
});
