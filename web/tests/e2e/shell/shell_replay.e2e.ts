/** K 棒重播（計畫書 §1.6、P5）：不偷看未來、步進與重建一致、線條隔離、離開後復原。 */
import { expect, test, type Page } from "@playwright/test";

import type { DrawingItem } from "../../../src/data";
import { bars, mockApi, openChart, synthetic, type Dataset } from "../chart_mock";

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
