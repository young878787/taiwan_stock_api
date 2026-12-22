/**
 * 5,000 根的互動效能。headless Chromium、無真 GPU：數字只代表這台機器，
 * rAF 回呼時間不含合成與點陣化。量測值印在測試輸出。
 */
import { expect, test, type Page } from "@playwright/test";

import type { ChartIndicator, DrawingTool } from "../../src/chart";
import { bars, chartBox, mockApi, openChart, synthetic } from "./chart_mock";

const ALL = ["sma", "ema", "boll", "vol_ma", "macd", "rsi", "kd"];
/** 改參數「重算＋重繪」的預算（毫秒，一個 60 Hz 影格）。 */
const BUDGET_MS = 16;
/** 「均線組」樣版的天數。 */
const MA_GROUP = [5, 10, 20, 60, 120, 240];
/**
 * 量測前讓 CPU 忙這麼久，避免量到省電降頻（governor powersave 下閒置後量到的耗時可達約 4 倍）。
 * 預算斷言用暖機後的數字；閒置後的數字照樣印出來。
 */
const WARMUP_MS = 50;

declare global {
  interface Window {
    __perf: { busy: number; frames: number[]; sampling: boolean };
  }
}

const quantile = (values: number[], q: number) => {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] ?? NaN;
};
const ms = (value: number) => `${value.toFixed(1)} ms`;
const print = (line: string) => process.stdout.write(`${line}\n`);

async function open5000(page: Page): Promise<void> {
  // 包住 rAF，累計每個回呼的主執行緒時間（圖庫在 rAF 內繪製）
  await page.addInitScript(() => {
    window.__perf = { busy: 0, frames: [], sampling: false };
    const raf = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (callback) =>
      raf((time) => {
        const start = performance.now();
        callback(time);
        window.__perf.busy += performance.now() - start;
      });
  });
  await mockApi(page, [synthetic("5000", 5000, 250)]);
  await openChart(page, "5000");
  expect(await bars(page)).toHaveLength(5000);
  await page.evaluate((ids) => window.__demo.port.setIndicators(ids.map((id) => ({ id }))), ALL);
  await page.waitForTimeout(300);
}

/** 連續影格間隔。 */
async function sample(page: Page, action: () => Promise<void>) {
  await page.evaluate(() => {
    window.__perf = { busy: 0, frames: [], sampling: true };
    let last = 0;
    const tick = (time: number) => {
      if (last) window.__perf.frames.push(time - last);
      last = time;
      if (window.__perf.sampling) window.requestAnimationFrame(tick);
    };
    window.requestAnimationFrame(tick);
  });
  await action();
  return page.evaluate(() => {
    window.__perf.sampling = false;
    return { frames: window.__perf.frames, busy: window.__perf.busy };
  });
}

function report(label: string, { frames, busy }: { frames: number[]; busy: number }): void {
  const total = frames.reduce((sum, f) => sum + f, 0);
  print(
    `[perf] ${label}：影格 ${frames.length}，平均 ${((1000 * frames.length) / total).toFixed(1)} fps，` +
      `p95 ${ms(quantile(frames, 0.95))}，最長 ${ms(Math.max(...frames))}，rAF 回呼平均 ${ms(busy / frames.length)}`,
  );
}

test("5,000 根拖曳與縮放的影格時間", async ({ page }) => {
  await open5000(page);
  const box = await chartBox(page);
  const [x, y] = [box.x + 600, box.y + 150];

  const drag = async () => {
    for (let round = 0; round < 3; round++) {
      await page.mouse.move(box.x + 200, y);
      await page.mouse.down();
      await page.mouse.move(box.x + 1100, y, { steps: 60 });
      await page.mouse.up();
    }
  };
  report("拖曳（預設縮放）", await sample(page, drag));

  await page.mouse.move(x, y);
  const zoom = await sample(page, async () => {
    for (const delta of [200, -200]) {
      for (let i = 0; i < 40; i++) await page.mouse.wheel(0, delta);
    }
  });
  report("滾輪縮放（拉到最小再放大）", zoom);

  for (let i = 0; i < 40; i++) await page.mouse.wheel(0, 200);
  const visible = await page.evaluate(() => {
    const { port } = window.__demo;
    const viewport = port.getViewport();
    const dates = port.getBars().map((b) => b.date);
    return dates.indexOf(viewport?.to ?? "") - dates.indexOf(viewport?.from ?? "") + 1;
  });
  report(`拖曳（縮到最小，畫面約 ${visible} 根）`, await sample(page, drag));
  expect(visible).toBeGreaterThan(500);
});

test("5,000 根改指標參數：重算＋重繪", async ({ page }) => {
  await open5000(page);
  // 一次量測＝setIndicators 到微任務清空（重算、版面）＋其後兩個影格內的 rAF 回呼（繪製）
  const measure = (changed: string[], rounds: number, warmup = WARMUP_MS) =>
    page.evaluate(
      async ([ids, all, count, warm]) => {
        const frame = () => new Promise((resolve) => window.requestAnimationFrame(resolve));
        const macrotask = () =>
          new Promise<void>((resolve) => {
            const channel = new MessageChannel();
            channel.port1.onmessage = () => resolve();
            channel.port2.postMessage(null);
          });
        const times: number[] = [];
        for (let round = 0; round < count; round++) {
          const list = all.map((id): ChartIndicator => {
            if (!ids.includes(id)) return { id };
            const step = 5 + (round % 10);
            if (id === "macd") return { id, params: { fast: step, slow: 26 + step, signal: 9 } };
            if (id === "vol_ma") return { id, params: { short: step, long: 20 + step } };
            return { id, params: { n: step + 5 } };
          });
          await frame();
          await frame();
          window.__perf.busy = 0;
          for (const until = performance.now() + warm; performance.now() < until; );
          const start = performance.now();
          window.__demo.port.setIndicators(list);
          await macrotask();
          const compute = performance.now() - start;
          const inline = window.__perf.busy;
          await frame();
          await frame();
          times.push(compute + window.__perf.busy - inline);
        }
        return { times, errors: window.__demo.errors.length };
      },
      [changed, ALL, rounds, warmup] as const,
    );

  const single = await measure(["sma"], 30);
  const every = await measure(ALL, 30);
  const idle = await measure(["sma"], 30, 0);
  expect(single.errors + every.errors + idle.errors).toBe(0);
  for (const [label, { times }] of [
    ["改 1 個指標（畫面上 7 個）", single],
    ["7 個指標同時改", every],
    ["改 1 個指標（閒置後、不暖機）", idle],
  ] as const) {
    print(`[perf] ${label}：中位數 ${ms(quantile(times, 0.5))}，p95 ${ms(quantile(times, 0.95))}，最長 ${ms(Math.max(...times))}`);
  }
  expect(quantile(single.times, 0.5)).toBeLessThanOrEqual(BUDGET_MS);
});

test("5,000 根重播：前進一根（7 個指標）", async ({ page }) => {
  await open5000(page);
  const result = await page.evaluate(
    async ([warm, rounds]) => {
      const { port } = window.__demo;
      const frame = () => new Promise((resolve) => window.requestAnimationFrame(resolve));
      const macrotask = () =>
        new Promise<void>((resolve) => {
          const channel = new MessageChannel();
          channel.port1.onmessage = () => resolve();
          channel.port2.postMessage(null);
        });
      const dates = port.getBars().map((b) => b.date);
      port.setReplay(dates[dates.length - rounds - 5] ?? null);
      const times: number[] = [];
      const step: number[] = [];
      for (let round = 0; round < rounds; round++) {
        await frame();
        await frame();
        window.__perf.busy = 0;
        for (const until = performance.now() + warm; performance.now() < until; );
        const start = performance.now();
        port.stepReplay(1);
        step.push(performance.now() - start);
        await macrotask();
        const compute = performance.now() - start;
        const inline = window.__perf.busy;
        await frame();
        await frame();
        times.push(compute + window.__perf.busy - inline);
      }
      return { times, step, bars: port.getBars().length, date: port.getReplay()?.date, expected: dates[dates.length - 5] };
    },
    [WARMUP_MS, 40] as const,
  );
  expect(result.date).toBe(result.expected);
  print(
    `[perf] 重播前進一根（${result.bars} 根、7 個指標）：中位數 ${ms(quantile(result.times, 0.5))}，p95 ${ms(quantile(result.times, 0.95))}，` +
      `最長 ${ms(Math.max(...result.times))}；其中 stepReplay 同步部分中位數 ${ms(quantile(result.step, 0.5))}`,
  );
  expect(quantile(result.times, 0.5)).toBeLessThanOrEqual(BUDGET_MS);
});

/** 每種工具的錨點數；手繪另給 60 點。 */
const POINTS: Record<DrawingTool, number> = {
  trend_line: 2, ray: 2, horizontal_line: 1, horizontal_ray: 1, vertical_line: 1, cross_line: 1, arrow: 2,
  parallel_channel: 3, rectangle: 2, ellipse: 2, triangle: 3, polyline: 6, brush: 60, highlighter: 60,
  fib_retracement: 2, fib_extension: 3, fib_channel: 3, long_position: 3, short_position: 3,
  text: 1, callout: 2, price_label: 1, measure: 2, limit_price: 1,
};

test("5,000 根＋畫面上 200 條線（24 種工具輪流）：拖動其中一條與平移", async ({ page }) => {
  await open5000(page);
  const target = await page.evaluate((counts) => {
    const { port } = window.__demo;
    const shown = port.getBars().slice(-110, -10);
    const tools = Object.keys(counts) as (keyof typeof counts)[];
    let seed = 11;
    const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
    const items = Array.from({ length: 200 }, (_, i) => {
      const tool = i === 199 ? "trend_line" : (tools[i % tools.length] as (typeof tools)[number]);
      const first = Math.floor(random() * 60);
      const points = Array.from({ length: counts[tool] }, (_, k) => {
        const bar = shown[Math.min(99, first + (counts[tool] > 6 ? Math.floor(k / 3) : k * 12))];
        return { time: bar?.date ?? "", price_raw: Math.round((bar?.close ?? 0) * (0.97 + random() * 0.06) * 100) / 100 };
      });
      if (tool.endsWith("position")) {
        const entry = points[0]?.price_raw ?? 0;
        const sign = tool === "long_position" ? 1 : -1;
        points[1] = { time: points[2]?.time ?? "", price_raw: entry * (1 + 0.06 * sign) };
        points[2] = { time: points[2]?.time ?? "", price_raw: entry * (1 - 0.03 * sign) };
      }
      return {
        id: `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
        tool,
        points: points as [(typeof points)[number]],
        ...((tool === "text" || tool === "callout") && { text: "備註" }),
        created_mode: "raw" as const,
        created_at: "2026-12-23T00:00:00Z",
      };
    });
    port.setDrawings({ schema_version: 2, symbol: "5000", interval: "1d", items });
    const { x, y } = port.getDrawingViews().at(-1)?.anchors[0] ?? {};
    return { x: x as number, y: y as number, id: items[199]?.id, count: port.getDrawingViews().length };
  }, POINTS);
  expect(target.count).toBe(200);
  const box = await chartBox(page);
  await page.waitForTimeout(300);

  const idle = await sample(page, () => page.waitForTimeout(500));
  report("200 條線、靜止", idle);
  // 每個影格都派送一次移動（滑鼠指令往返太慢，約三個影格才動一次），量「事件處理＋重繪」
  await page.mouse.move(box.x + target.x, box.y + target.y);
  await page.mouse.down();
  const drag = await page.evaluate(
    async ([left, top]) => {
      const main = document.elementFromPoint(left, top) as HTMLElement;
      const frames: number[] = [];
      const work: number[] = [];
      let last = 0;
      for (let i = 0; i < 240; i++) {
        const time = await new Promise<number>((resolve) => window.requestAnimationFrame(resolve));
        if (last) frames.push(time - last);
        last = time;
        // 上一格的繪製在這一格的 rAF 內做完
        work.push(window.__perf.busy);
        window.__perf.busy = 0;
        const start = performance.now();
        const at = { clientX: left + 150 * Math.sin(i / 20), clientY: top + 80 * Math.cos(i / 15) };
        main.dispatchEvent(new PointerEvent("pointermove", { ...at, pointerId: 1, isPrimary: true, buttons: 1, bubbles: true }));
        window.__perf.busy += performance.now() - start;
      }
      return { frames, work: work.slice(2) };
    },
    [box.x + target.x, box.y + target.y] as const,
  );
  await page.mouse.up();
  const total = drag.frames.reduce((sum, f) => sum + f, 0);
  print(
    `[perf] 200 條線、每影格拖動一條的端點（7 個指標）：平均 ${((1000 * drag.frames.length) / total).toFixed(1)} fps，影格 p95 ${ms(quantile(drag.frames, 0.95))}，` +
      `事件＋重繪 中位數 ${ms(quantile(drag.work, 0.5))}、p95 ${ms(quantile(drag.work, 0.95))}、最長 ${ms(Math.max(...drag.work))}`,
  );
  expect(quantile(drag.work, 0.5)).toBeLessThanOrEqual(BUDGET_MS);
  expect(await page.evaluate(() => window.__demo.port.selectedDrawing())).toBe(target.id);
  await page.evaluate(() => window.__demo.port.setIndicators([]));
  await page.waitForTimeout(200);
  report("200 條線、平移圖表（無指標）", await sample(page, async () => {
    await page.evaluate(() => window.__demo.port.setDrawingsLocked(true));
    await page.mouse.move(box.x + 900, box.y + 60);
    await page.mouse.down();
    for (let round = 0; round < 3; round++) {
      await page.mouse.move(box.x + 600, box.y + 60, { steps: 40 });
      await page.mouse.move(box.x + 900, box.y + 60, { steps: 40 });
    }
    await page.mouse.up();
  }));
  await page.screenshot({ path: "test-results/perf-200-lines.png" });
  expect(await page.evaluate(() => window.__demo.errors)).toEqual([]);
});

test("5,000 根＋均線組 6 條：重算；再加 3 檔比較：拖曳", async ({ page }) => {
  await open5000(page);
  const times = await page.evaluate(
    async ([days, warm]) => {
      const frame = () => new Promise((resolve) => window.requestAnimationFrame(resolve));
      const measured: number[] = [];
      for (let round = 0; round < 30; round++) {
        await frame();
        await frame();
        for (const until = performance.now() + warm; performance.now() < until; );
        window.__perf.busy = 0;
        const start = performance.now();
        // 六條一起換天數：全部重算
        window.__demo.port.setIndicators(days.map((n) => ({ id: "sma", params: { n: n + 1 + (round % 5) } })));
        await new Promise((resolve) => setTimeout(resolve));
        const [compute, inline] = [performance.now() - start, window.__perf.busy];
        await frame();
        await frame();
        measured.push(compute + window.__perf.busy - inline);
      }
      return measured;
    },
    [MA_GROUP, WARMUP_MS] as const,
  );
  print(`[perf] 均線組 6 條同時改天數：中位數 ${ms(quantile(times, 0.5))}，p95 ${ms(quantile(times, 0.95))}，最長 ${ms(Math.max(...times))}`);

  const lines = await page.evaluate(() => {
    const { port } = window.__demo;
    const source = port.getBars();
    port.setCompare(
      ["#4c6ef5", "#e8890c", "#0c8599"].map((color, k) => {
        const close = Int32Array.from(source, (bar, i) => Math.round(bar.close * (1 + 0.2 * Math.sin(i / (30 + 20 * k))) * 100));
        const columns = {
          n: source.length,
          priceScale: 100,
          date: Int32Array.from(source, (bar) => Date.parse(`${bar.date}T00:00:00Z`) / 86_400_000),
          open: close,
          high: close,
          low: close,
          close,
          volumeShares: new Float64Array(source.length),
          turnoverTwd: new Float64Array(source.length),
        };
        return { symbol: `231${k}`, color, bars: columns, meta: { tick_rule: "stock", adjust_events: [], provisional_volume_date: null } as never };
      }),
    );
    return port.getLatest()?.compare?.length;
  });
  expect(lines).toBe(3);
  const box = await chartBox(page);
  const result = await sample(page, async () => {
    for (let round = 0; round < 3; round++) {
      await page.mouse.move(box.x + 200, box.y + 150);
      await page.mouse.down();
      await page.mouse.move(box.x + 1100, box.y + 150, { steps: 60 });
      await page.mouse.up();
    }
  });
  report("均線組＋3 檔比較，拖曳", result);
  expect(await page.evaluate(() => window.__demo.errors.length)).toBe(0);
  expect(quantile(times, 0.5)).toBeLessThanOrEqual(BUDGET_MS);
  expect(result.busy / result.frames.length).toBeLessThanOrEqual(BUDGET_MS);
});
