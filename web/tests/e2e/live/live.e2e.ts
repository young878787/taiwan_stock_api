/** 盤中行情與分K：週期鈕、跳動的最後一根、當日暫時日K、狀態、線條時刻、重播限制。 */
import { expect, test, type Page } from "@playwright/test";

import type { IntradayBarsResponse } from "../../../src/data";
import { bars, clickChart, mockApi, openChart, schemaErrors, synthetic, views, waitForSave, type Dataset } from "../chart_mock";
import { area, clickAt, datasets, drawTrendLine, mockShell, openShell, switchTo } from "../shell/shell_mock";
import { mockLive } from "./live_mock";

const DATA = datasets()[0] as Dataset;
const period = (page: Page, name: string) => page.getByRole("group", { name: "週期" }).getByRole("button", { name, exact: true });
const legendDate = (page: Page) => page.getByTestId("legend-date");
const price = (page: Page) => page.getByTestId("last-price");

test.describe("看盤頁", () => {
  test("日K 接上今天的暫時棒，隨推送跳動；自選與詳情同步", async ({ page }) => {
    const mock = await mockShell(page);
    const live = await mockLive(page, DATA);
    await openShell(page);
    await expect(legendDate(page)).toHaveText(live.today);
    await expect(price(page)).toHaveText((live.prev + 1.3).toFixed(1));
    await expect(page.locator(".legend-main")).toContainText("量為暫值");
    await expect(page.getByTestId("live-status")).toHaveText("行情即時");
    await expect(page.getByTestId("detail-date")).toContainText(`${live.today} 盤中 09:31`);
    expect(live.focus).toContain("2330");

    await live.push(page, "2330", { close: live.prev + 1.9, time: `${live.today}T09:32:05+08:00` });
    await expect(price(page)).toHaveText((live.prev + 1.9).toFixed(1));
    await expect(page.getByTestId("detail-close")).toHaveText((live.prev + 1.9).toFixed(1));
    await expect(area(page)).toHaveAttribute("data-bars", "601");

    // 週K：今天併入當週那根
    await period(page, "週").click();
    await expect(legendDate(page)).toHaveText(live.today);
    expect(mock.pageErrors).toEqual([]);
  });

  test("分K：15 分、1 小時、4 小時，換根、缺漏標示、換標的", async ({ page }) => {
    const mock = await mockShell(page);
    const live = await mockLive(page, DATA);
    await openShell(page);
    await period(page, "15分").click();
    await expect(legendDate(page)).toHaveText(`${live.today} 09:30`);
    await expect(price(page)).toHaveText((live.prev + 1.3).toFixed(1));
    await expect.poll(() => [...mock.layouts.values()][0]?.interval).toBe("15m");

    const row = [`${live.today}T09:45`, live.prev + 1.3, live.prev + 1.6, live.prev + 1.3, live.prev + 1.6, 9000] as const;
    const { columns } = (live.intraday.get("2330") as IntradayBarsResponse);
    columns.time.push(row[0]);
    columns.open.push(row[1]);
    columns.high.push(row[2]);
    columns.low.push(row[3]);
    columns.close.push(row[4]);
    columns.volume_shares.push(row[5]);
    columns.complete.push(true);
    await live.push(page, "2330", {
      close: row[4],
      time: `${live.today}T09:46:05+08:00`,
      bar: { time: row[0], open: row[1], high: row[2], low: row[3], close: row[4], volume_shares: row[5], complete: true },
    });
    await expect(legendDate(page)).toHaveText(`${live.today} 09:45`);

    await period(page, "1時").click();
    await expect(legendDate(page)).toHaveText(`${live.today} 09:00`);
    await expect(price(page)).toHaveText((live.prev + 1.6).toFixed(1));
    await expect(page.locator(".legend-main")).toContainText("不完整");
    await period(page, "4時").click();
    await expect(legendDate(page)).toHaveText(`${live.today} 09:00`);

    await switchTo(page, "2317", "2317");
    await expect(page.getByTestId("intraday-note")).toContainText("還沒有分K");
    await period(page, "日").click();
    await expect(page.getByTestId("intraday-note")).toHaveCount(0);
    await expect(legendDate(page)).toHaveText("2008-04-18");
    expect(mock.pageErrors).toEqual([]);
  });

  test("分K 不支援重播：擋下並說明；重播中切到分K 會先離開", async ({ page }) => {
    await mockShell(page);
    const live = await mockLive(page, DATA);
    await openShell(page);
    await period(page, "15分").click();
    await expect(legendDate(page)).toHaveText(`${live.today} 09:30`);
    await page.getByRole("button", { name: "重播", exact: true }).click();
    await expect(page.locator(".status-bar")).toContainText("分K 不支援重播");
    await expect(area(page)).not.toHaveAttribute("data-replay");

    await period(page, "日").click();
    await page.getByRole("button", { name: "重播", exact: true }).click();
    await clickAt(page, 0.5, 0.4);
    await expect(area(page)).toHaveAttribute("data-replay");
    const date = await area(page).getAttribute("data-replay");
    // 重播中的推送不得露出今天
    await live.push(page, "2330", { close: live.prev + 2, time: `${live.today}T09:33:05+08:00` });
    await expect(legendDate(page)).toHaveText(date as string);
    await period(page, "15分").click();
    await expect(area(page)).not.toHaveAttribute("data-replay");
    await expect(legendDate(page)).toHaveText(`${live.today} 09:30`);
    await period(page, "日").click();
    await expect(price(page)).toHaveText((live.prev + 2).toFixed(1));
  });

  test("分K 上畫的線記下時刻，切到日K 仍在同一天", async ({ page }) => {
    const mock = await mockShell(page);
    await mockLive(page, DATA);
    await openShell(page);
    await period(page, "15分").click();
    await expect(legendDate(page)).toContainText("09:30");
    await drawTrendLine(page);
    const saved = await waitForSave(mock, ({ items }) => items.length === 1);
    expect(saved.items[0]?.points.every(({ clock }) => /^\d\d:(00|15|30|45)$/.test(clock ?? ""))).toBe(true);
    expect(schemaErrors(saved)).toBe("");
  });

  test("手機：週期收在選單裡", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockShell(page);
    const live = await mockLive(page, DATA);
    await openShell(page);
    await page.getByRole("button", { name: "週期", exact: true }).click();
    await page.getByRole("menuitemradio", { name: "15分 K" }).click();
    await expect(legendDate(page)).toHaveText(`${live.today} 09:30`);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  });

  test("30 分鐘沒動作就暫停，在圖上動一下就恢復", async ({ page }) => {
    await page.clock.install();
    await mockShell(page);
    const live = await mockLive(page, DATA);
    await openShell(page);
    const badge = page.getByTestId("live-status");
    await expect(badge).toHaveText("行情即時");
    await page.clock.fastForward("31:00");
    await expect(badge).toHaveText("已暫停更新，動一下就恢復");
    const paused = live.focus.length;
    await page.clock.runFor(120_000);
    expect(live.focus).toHaveLength(paused);
    const box = await area(page).boundingBox();
    if (!box) throw new Error("圖表沒有顯示");
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await expect(badge).not.toHaveText("已暫停更新，動一下就恢復");
    await expect.poll(() => live.focus.length).toBe(paused + 1);
  });

  test("狀態：延遲、中斷、收盤", async ({ page }) => {
    await mockShell(page);
    const live = await mockLive(page, DATA);
    await openShell(page);
    const badge = page.getByTestId("live-status");
    for (const [status, text] of [
      [{ state: "delayed", delay_s: 48 }, /行情延遲 (4[89]|5\d) 秒/],
      [{ state: "down", reason: "failures" }, "行情中斷"],
      [{ state: "closed", reason: null }, "行情已收盤"],
    ] as const) {
      live.status = { ...live.status, ...status };
      await live.push(page, "2330", {});
      await expect(badge).toHaveText(text);
    }
  });
});

test.describe("圖表介面", () => {
  test("最後一根更新時，看哪裡、正在畫的線都不受影響", async ({ page }) => {
    const mock = await mockApi(page, [synthetic("2330", 600, 250)]);
    await openChart(page, "2330");
    const day = "2008-04-18";
    const setIntraday = (count: number, close: number) =>
      page.evaluate(
        ([n, last, d]) => {
          const time = Array.from({ length: n }, (_, i) => {
            const date = new Date(Date.parse(`${d}T00:00:00Z`) - (39 - Math.floor(i / 18)) * 86_400_000).toISOString().slice(0, 10);
            const minute = 540 + (i % 18) * 15;
            return `${date}T${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
          });
          const flat = (value: number) => time.map((_, i) => (i === n - 1 ? last : value));
          window.__demo.port.setIntraday({ time, open: flat(100), high: flat(101).map((v) => Math.max(v, last)), low: flat(99), close: flat(100), volume_shares: flat(1000), complete: time.map(() => true) });
        },
        [count, close, day] as const,
      );
    await setIntraday(700, 100);
    await page.evaluate(() => window.__demo.port.setInterval("15m"));
    expect(await bars(page)).toHaveLength(700);
    const latest = await page.evaluate(() => window.__demo.port.getViewport());
    expect(latest?.to).toBe((await bars(page)).at(-1)?.date);

    await page.evaluate(() => window.__demo.port.scrollBars(-200));
    const before = await page.evaluate(() => window.__demo.port.getViewport());
    await page.evaluate(() => window.__demo.port.startDrawing("trend_line"));
    await clickChart(page, 300, 200);
    await setIntraday(700, 103);
    await setIntraday(701, 104);
    expect((await bars(page)).at(-1)?.close).toBe(104);
    const after = await page.evaluate(() => window.__demo.port.getViewport());
    expect([after?.from, after?.to, after?.barWidth]).toEqual([before?.from, before?.to, before?.barWidth]);
    expect(await page.evaluate(() => window.__demo.port.activeTool())).toBe("trend_line");
    await clickChart(page, 500, 250);
    await expect.poll(async () => (await views(page)).length).toBe(1);
    const [line] = await views(page);
    expect(line?.anchors.every(({ clock }) => clock !== undefined)).toBe(true);

    // 日K 看著很早以前時切到分K：停在最舊的一根，不會捲到空白
    await page.evaluate(() => {
      window.__demo.port.setInterval("1d");
      window.__demo.port.scrollToEarliest();
      window.__demo.port.setInterval("15m");
    });
    expect(await page.evaluate(() => window.__demo.port.getViewport())).not.toBeNull();
    expect(mock.pageErrors).toEqual([]);
  });
});
