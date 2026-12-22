/**
 * 5,000 根的互動效能。headless Chromium、無真 GPU：數字只代表這台機器，
 * rAF 回呼時間不含合成與點陣化。量測值印在測試輸出。
 */
import { expect, test, type Page } from "@playwright/test";

import type { ChartIndicator } from "../../src/chart";
import { bars, chartBox, mockApi, openChart, synthetic } from "./chart_mock";

const ALL = ["sma", "ema", "boll", "vol_ma", "macd", "rsi", "kd"];
/** 改參數「重算＋重繪」的預算（毫秒，一個 60 Hz 影格）。 */
const BUDGET_MS = 16;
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
