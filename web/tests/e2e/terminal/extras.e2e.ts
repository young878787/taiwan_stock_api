/** 籌碼副圖、除權息標記、比較（第二期計畫書 §1.4，V5、V6、V11）。 */
import { expect, test, type Page } from "@playwright/test";

import type { ChipsPane } from "../../../src/chart/port";
import type { Layout } from "../../../src/data";
import { chartBox, mockApi, openChart, synthetic, type Dataset } from "../chart_mock";
import { chips, LAST } from "../shell/shell_fixtures";
import { area, datasets, mockShell, openShell, switchTo, type ShellMock } from "../shell/shell_mock";

type Event = Dataset["events"][number];
type Bars = Dataset["tail"];

/** 每根收盤乘上 factor(第幾根)；其餘價格同比例。 */
function scaled(symbol: string, factor: (i: number) => number, from = 0): Dataset {
  const { hist, tail } = synthetic(symbol, 600, 250);
  const bars = [...hist, ...tail].map((bar, i): Bars[number] => {
    const by = (price: number) => Math.round(price * factor(i) * 100) / 100;
    return { ...bar, open: by(bar.open), high: by(bar.high), low: by(bar.low), close: by(bar.close) };
  });
  return { symbol, hist: bars.slice(from, Math.max(from, 350)), tail: bars.slice(Math.max(from, 350)), events: [] };
}

const allBars = ({ hist, tail }: Dataset): Bars => [...hist, ...tail];

function eventAt(data: Dataset, i: number, kind: Event["kind"]): Event {
  const all = allBars(data);
  const prev = all[i - 1]?.close as number;
  return { ex_date: all[i]?.date as string, prev_close: prev, ref_price: Math.round(prev * 95) / 100, kind };
}

/** 預放一份版面，開啟時就帶著籌碼或比較。 */
function presetLayout(mock: ShellMock, patch: Partial<Layout>): void {
  const id = "0b7c4d0e-5a51-4c0e-9d3a-3f0f5a6b7c8d";
  mock.layouts.set(id, {
    schema_version: 1,
    id,
    name: "測試",
    interval: "1d",
    adjust: "none",
    indicators: [{ id: "vol_ma", params: { short: 5, long: 20 } }],
    updated_at: "2026-12-01T00:00:00Z",
    ...patch,
  });
}
const savedLayout = (mock: ShellMock) => [...mock.layouts.values()][0];

const chipsRow = (page: Page, kind: "institutional" | "margin") => page.getByTestId(`chips-${kind}`);
const compareRow = (page: Page, symbol: string) => page.getByTestId(`compare-${symbol}`);
const marks = (page: Page) => page.locator(".ext-mark:visible");
const scaleButton = (page: Page, name: string) => page.getByRole("group", { name: "價格座標" }).getByRole("button", { name, exact: true });

test.describe("籌碼副圖", () => {
  const both: Layout["chips"] = [
    { kind: "institutional", series: "total" },
    { kind: "margin", series: "margin_balance" },
  ];

  test("圖例列出該日全部序列；換序列、週 K 加總、隱藏、移除", async ({ page }) => {
    const mock = await mockShell(page);
    presetLayout(mock, { chips: both });
    await openShell(page);
    const row = chipsRow(page, "institutional");
    // 最後一日：外資 6234−2000、投信 0−65、自營商 30−530
    await expect(row).toContainText(/合計 \+3,669\s*外資 \+4,234\s*投信 [-−]65\s*自營商 [-−]500 張/);
    await expect(chipsRow(page, "margin")).toContainText(/融資餘額 25,480\s*融券餘額 312 張\s*券資比 1\.22%/);

    await page.getByRole("combobox", { name: "融資融券的序列" }).selectOption({ label: "券資比" });
    await expect.poll(() => savedLayout(mock)?.chips?.[1]).toMatchObject({ kind: "margin", series: "short_ratio" });

    await page.getByRole("button", { name: "週", exact: true }).click();
    // 04-14～04-18 五日外資加總：3200−900−1800+1100+4234
    await expect(row).toContainText("外資 +5,834");
    await page.getByRole("button", { name: "日", exact: true }).click();

    await row.hover();
    await row.getByRole("button", { name: "隱藏 三大法人" }).click();
    await expect(row).not.toContainText("外資 +");
    await row.getByRole("button", { name: "顯示 三大法人" }).click();
    await expect(row).toContainText("外資 +4,234");
    await row.getByRole("button", { name: "移除 三大法人" }).click();
    await expect(row).toHaveCount(0);
    await expect(chipsRow(page, "margin")).toBeVisible();
    await expect.poll(() => savedLayout(mock)?.chips?.length).toBe(1);
    expect(mock.pageErrors).toEqual([]);
  });

  test("沒有資料寫明標的與種類；載入失敗只影響副圖，重試後恢復", async ({ page }) => {
    const mock = await mockShell(page);
    presetLayout(mock, { chips: both });
    let failing = true;
    await page.route("**/api/v2/chips/*", (route) => {
      const url = new URL(route.request().url());
      const kind = url.searchParams.get("kind") ?? "";
      if (kind === "margin" && failing) return route.fulfill({ status: 500, json: { detail: "boom" } });
      const full = chips("2330", kind);
      if (kind === "margin") return route.fulfill({ json: full });
      const empty = Object.fromEntries(Object.keys(full.columns).map((name) => [name, []]));
      return route.fulfill({ json: { ...full, columns: empty } });
    });
    await openShell(page);
    await expect(page.getByText("2330 沒有三大法人資料", { exact: true })).toBeVisible();
    const alert = page.getByRole("alert").filter({ hasText: "載入失敗" });
    await expect(alert).toBeVisible();
    await expect(area(page)).toHaveAttribute("data-status", "ready");
    failing = false;
    await alert.getByRole("button", { name: "重試" }).click();
    await expect(chipsRow(page, "margin")).toContainText("融資餘額 25,480");
    await expect(alert).toHaveCount(0);
  });

  test("融資融券比日K 晚公布：標出資料至哪一天；移開最後一根就不標", async ({ page }) => {
    const mock = await mockShell(page);
    presetLayout(mock, { chips: [{ kind: "margin", series: "margin_balance" }] });
    await page.route("**/api/v2/chips/*", (route) => {
      const { columns, ...rest } = chips("2330", "margin");
      const short = Object.fromEntries(Object.entries(columns).map(([name, column]) => [name, column.slice(0, -1)]));
      return route.fulfill({ json: { ...rest, columns: short } });
    });
    await openShell(page);
    const row = chipsRow(page, "margin");
    await expect(row).toContainText("資料至 2008-04-17");
    await expect(row).toContainText("融資餘額 —");
    const box = await chartBox(page);
    await page.mouse.move(box.x + 300, box.y + 200);
    await expect(row).not.toContainText("資料至");
  });
});

test.describe("除權息標記", () => {
  const withEvents = (): Dataset[] => {
    const [main, ...rest] = datasets() as [Dataset, ...Dataset[]];
    return [{ ...main, events: [eventAt(main, 540, "cash_dividend"), eventAt(main, 570, "cash_and_stock"), eventAt(main, 572, "capital_reduction")] }, ...rest];
  };

  test("點擊與鍵盤都能開小卡；差額不叫股利；Esc 還焦點；切換標的後不見", async ({ page }) => {
    const mock = await mockShell(page, withEvents());
    await openShell(page);
    const mark = page.getByRole("button", { name: /除息$/ });
    await mark.click();
    const card = page.getByRole("dialog", { name: "除權息" });
    await expect(card).toContainText("前一日收盤");
    await expect(card).toContainText("參考價");
    await expect(card).toContainText(/差額.*[-−]5\.\d\d%/);
    await expect(card).not.toContainText("股利");
    await page.keyboard.press("Escape");
    await expect(card).toHaveCount(0);
    await expect(mark).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(card).toBeVisible();
    const box = await chartBox(page);
    await page.mouse.click(box.x + 200, box.y + 200);
    await expect(card).toHaveCount(0);
    await switchTo(page, "2317", "2317");
    await expect(marks(page)).toHaveCount(0);
    expect(mock.pageErrors).toEqual([]);
  });

  test("月 K 同一根多筆合併，卡片全列；在標記上拖曳是平移圖表", async ({ page }) => {
    await mockShell(page, withEvents());
    await openShell(page);
    // 完整歷史到齊時標記會重建
    await expect(area(page)).toHaveAttribute("data-bars", "600");
    await expect(marks(page)).toHaveCount(3);
    const box = await marks(page).first().boundingBox();
    if (!box) throw new Error("找不到標記");
    await page.mouse.move(box.x + 4, box.y + 4);
    await page.mouse.down();
    await page.mouse.move(box.x - 60, box.y + 4, { steps: 5 });
    await page.mouse.up();
    await expect(page.getByRole("dialog", { name: "除權息" })).toHaveCount(0);

    await page.getByRole("button", { name: "月", exact: true }).click();
    const merged = page.getByRole("button", { name: /除權息、.*減資$/ });
    await merged.click();
    await expect(page.getByRole("dialog", { name: "除權息" }).getByRole("heading")).toHaveCount(2);
  });

  test("版面關閉標記就不畫", async ({ page }) => {
    const mock = await mockShell(page, withEvents());
    presetLayout(mock, { marks: { ex_dividend: false } });
    await openShell(page);
    await expect(marks(page)).toHaveCount(0);
  });
});

test.describe("比較", () => {
  const compare = (...symbols: string[]): Partial<Layout> => ({
    compare: symbols.map((symbol, i) => ({ symbol, color: ["#4c6ef5", "#8d6243", "#e8890c"][i] as string })),
    price_scale: "percent",
  });
  /** 2317 每根多漲 0.1%；2303 從第 500 根才上市。 */
  const three = () => [synthetic("2330", 600, 250), scaled("2317", (i) => 1.001 ** i), scaled("2303", () => 0.5, 500)];

  test("漲跌幅以畫面最左一根為 0%，捲動後重算；上市較晚的標出起算日", async ({ page }) => {
    const data = three();
    const mock = await mockShell(page, data);
    presetLayout(mock, compare("2317", "2303"));
    await openShell(page);
    await page.getByRole("button", { name: "6月", exact: true }).click();
    const box = await chartBox(page);
    const all = data.map(allBars);
    /** 十字線所在那根的日期與兩檔的漲跌幅（圖例的文字）。 */
    const read = async (x: number) => {
      await page.mouse.move(box.x + x, box.y + 200);
      const date = await page.getByTestId("legend-date").innerText();
      return { date, legend: await compareRow(page, "2317").innerText() };
    };
    const closeOf = (k: number, date: string) => all[k]?.find((bar) => bar.date === date)?.close as number;
    /** 圖例的漲跌幅必須等於以 left 那根收盤為基準的手算值。 */
    const check = async (x: number, left: string) => {
      const { date } = await read(x);
      const change = (closeOf(1, date) / closeOf(1, left) - 1) * 100;
      await expect(compareRow(page, "2317")).toContainText(`${Math.abs(change).toFixed(2)}%`);
    };
    // 最左一根可能只露出右半邊
    const { date: left } = await read(0);
    await expect(compareRow(page, "2317")).toContainText("0.00%");
    await check(500, left);
    await check(700, left);
    await page.mouse.wheel(0, 600);
    const { date: moved } = await read(0);
    expect(moved).not.toBe(left);
    await expect(compareRow(page, "2317")).toContainText("0.00%");
    await check(500, moved);
    await expect(compareRow(page, "2303")).toContainText(`自 ${all[2]?.[0]?.date} 起`);
    await expect(page.getByTitle("除息跳空會算成下跌；改用前復權可避免")).toHaveText("未含息");
    expect(mock.pageErrors).toEqual([]);
  });

  test("對話框：滿 3 檔停用、不列主標的；移除最後一檔座標還原，再加回又是百分比", async ({ page }) => {
    const mock = await mockShell(page, [...three(), scaled("2454", () => 2)]);
    presetLayout(mock, compare("2317", "2303"));
    await openShell(page);
    await page.getByRole("button", { name: "新增比較" }).click();
    const dialog = page.getByRole("dialog", { name: "比較" });
    const search = dialog.getByRole("textbox", { name: "要比較的標的" });
    await expect(search).toBeFocused();
    await search.fill("2330");
    await expect(dialog.getByRole("button", { name: "比較 2330" })).toHaveCount(0);
    await search.fill("2454");
    await page.keyboard.press("Enter");
    await expect(dialog.getByRole("status")).toHaveText("最多比較 3 檔");
    await expect(dialog.getByRole("button", { name: "2454 已在比較中" })).toBeDisabled();
    for (const symbol of ["2317", "2303", "2454"]) await dialog.getByRole("button", { name: `移除比較 ${symbol}` }).click();
    await expect(scaleButton(page, "線性")).toHaveAttribute("aria-pressed", "true");
    await search.fill("2317");
    await page.keyboard.press("Enter");
    await expect(scaleButton(page, "%")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => savedLayout(mock)).toMatchObject({ price_scale: "percent", compare: [{ symbol: "2317" }] });
    await page.keyboard.press("Escape");
    await expect(compareRow(page, "2317")).toContainText("%");
  });

  test("點名稱切換主標的並從清單移除；一檔失敗只影響那一列，重試後恢復", async ({ page }) => {
    const mock = await mockShell(page, three());
    presetLayout(mock, compare("2317", "2303"));
    let failing = true;
    await page.route("**/api/v2/symbols/2303/meta", (route) => (failing ? route.fulfill({ status: 500, json: { detail: "boom" } }) : route.fallback()));
    await openShell(page);
    await expect(compareRow(page, "2303")).toContainText("載入失敗");
    await expect(compareRow(page, "2317")).toContainText("%");
    failing = false;
    await compareRow(page, "2303").getByRole("button", { name: "重試" }).click();
    await expect(compareRow(page, "2303")).toContainText("%");
    await compareRow(page, "2317").getByTitle("切換到 2317").click();
    await expect(area(page)).toHaveAttribute("data-symbol", "2317");
    await expect(compareRow(page, "2317")).toHaveCount(0);
    await expect(compareRow(page, "2303")).toBeVisible();
    await expect.poll(() => savedLayout(mock)?.compare?.map((c) => c.symbol)).toEqual(["2303"]);
  });
});

test("重播：T 之後的籌碼、比較標的、除權息不同，數值、匯出與整張圖的像素都相同", async ({ browser }) => {
  const mainData = synthetic("2330", 600, 250);
  const other = scaled("2317", (i) => 1 + Math.sin(i / 20) * 0.2);
  const T = mainData.tail[180]?.date as string;
  const events = [eventAt(mainData, 400, "cash_dividend"), eventAt(mainData, 520, "stock_dividend")];
  const otherEvents = [eventAt(other, 480, "cash_dividend")];
  const rewrite = (data: Dataset): Dataset => {
    const change = (bar: Bars[number], i: number) => (bar.date <= T ? bar : { ...bar, open: 300 + i, high: 330 + i, low: 290 + i, close: 310 + i });
    return { ...data, hist: data.hist.map(change), tail: data.tail.map(change) };
  };
  const future = eventAt(mainData, 580, "split");
  const variants = [
    { main: { ...mainData, events }, other: { ...other, events: otherEvents }, seed: 0 },
    { main: rewrite({ ...mainData, events: [...events, future] }), other: rewrite({ ...other, events: [...otherEvents, { ...future, ref_price: 40 }] }), seed: 7 },
  ];
  const chipsOf = (seed: number): Pick<ChipsPane, "data">["data"][] => {
    const date = mainData.tail.map((bar) => bar.date);
    // T 當天還沒公布：公布進度不能從之後的資料看出來
    const column = (k: number) => date.map((d, i) => (d === T ? null : d < T ? ((i * 37 + k * 11) % 90) * 1000 : seed === 0 ? null : (seed + i * k) * 9000));
    return [
      { date, foreign_buy: column(1), foreign_sell: column(2), investment_trust_buy: column(3), investment_trust_sell: column(4), dealer_buy: column(5), dealer_sell: column(6) },
      { date, margin_balance: column(7), margin_buy: column(8), margin_sell: column(9), short_balance: column(10), short_sell: column(11), short_cover: column(12) },
    ];
  };
  const results: unknown[] = [];
  for (const variant of variants) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    const mock = await mockApi(page, [variant.main]);
    await openChart(page, "2330");
    const seen: unknown[] = [];
    for (const [interval, adjust] of [["1d", "none"], ["1w", "forward"], ["1mo", "none"]] as const) {
      seen.push(
        await page.evaluate(
          async ([date, i, a, compared, comparedEvents, [institutional, margin]]) => {
            const { port } = window.__demo;
            const column = (key: "open" | "high" | "low" | "close") => Int32Array.from(compared, (b) => Math.round(b[key] * 100));
            const columns = {
              n: compared.length,
              priceScale: 100,
              date: Int32Array.from(compared, (b) => Date.parse(`${b.date}T00:00:00Z`) / 86_400_000),
              open: column("open"),
              high: column("high"),
              low: column("low"),
              close: column("close"),
              volumeShares: new Float64Array(compared.length),
              turnoverTwd: new Float64Array(compared.length),
            };
            port.setInterval(i);
            port.setAdjust(a);
            port.setPriceScale("percent");
            port.setMarks({ exDividend: true });
            port.setChips([
              { kind: "institutional", series: "total", data: institutional as never },
              { kind: "margin", series: "short_ratio", data: margin as never },
            ]);
            port.setCompare([{ symbol: "2317", color: "#4c6ef5", bars: columns, meta: { tick_rule: "stock", adjust_events: comparedEvents, provisional_volume_date: null } as never }]);
            port.setReplay(date);
            const settle = () => new Promise((r) => setTimeout(r, 150));
            await settle();
            port.unmount();
            port.mount(document.querySelector(".chart") as HTMLElement);
            await settle();
            port.showSince(port.getBars().at(-30)?.date ?? "");
            await settle();
            return {
              rows: port.getRows("all"),
              latest: port.getLatest(),
              marks: [...document.querySelectorAll(".ext-mark")].map((node) => node.getAttribute("aria-label")),
              picture: await port.snapshot("比對"),
            };
          },
          [T, interval, adjust, allBars(variant.other), variant.other.events, chipsOf(variant.seed)] as const,
        ),
      );
    }
    expect(seen).toMatchObject([
      { latest: { chips: [{ kind: "institutional" }, { kind: "margin" }], compare: [{ symbol: "2317" }] }, marks: [expect.stringMatching(/除息$/), expect.stringMatching(/除權$/)] },
      {},
      {},
    ]);
    results.push(seen);
    expect(mock.pageErrors).toEqual([]);
    await page.close();
  }
  expect(results[0]).toEqual(results[1]);
});

test("三檔比較：圖表輸出的漲跌幅與手算值誤差 ≤ 1e-9，第一列為 0%", async ({ page }) => {
  await mockApi(page, [synthetic("2330", 600, 250)]);
  await openChart(page, "2330");
  const result = await page.evaluate(async () => {
    const { port } = window.__demo;
    const bars = port.getBars();
    const items = [1, 2, 3].map((k) => {
      const column = (key: "open" | "high" | "low" | "close") => Int32Array.from(bars, (b, i) => Math.round(b[key] * 100 * (1 + Math.sin(i / (20 * k)) * 0.2)));
      const date = Int32Array.from(bars, (b) => Date.parse(`${b.date}T00:00:00Z`) / 86_400_000);
      const blank = new Float64Array(bars.length);
      const columns = { n: bars.length, priceScale: 100, date, open: column("open"), high: column("high"), low: column("low"), close: column("close"), volumeShares: blank, turnoverTwd: blank };
      return { symbol: `900${k}`, color: "#4c6ef5", bars: columns, meta: { tick_rule: "stock", adjust_events: [], provisional_volume_date: null } as never };
    });
    port.setPriceScale("percent");
    port.setCompare(items);
    const seen: { rows: number; first: (number | null)[]; worst: number }[] = [];
    for (const since of [-60, -200, -450]) {
      port.showSince(bars.at(since)?.date ?? "");
      await new Promise((r) => setTimeout(r, 200));
      const rows = port.getRows("visible");
      const start = bars.findIndex((b) => b.date === rows[0]?.bar.date);
      const errors = rows.flatMap((row, i) =>
        items.map(({ bars: { close } }, k) => Math.abs((row.compare?.[k]?.changePct ?? NaN) - ((close[start + i] as number) / (close[start] as number) - 1) * 100)),
      );
      seen.push({ rows: rows.length, first: rows[0]?.compare?.map((c) => c.changePct) ?? [], worst: Math.max(...errors) });
    }
    return seen;
  });
  expect(new Set(result.map((r) => r.rows)).size).toBe(3);
  for (const { first, worst } of result) {
    expect(first).toEqual([0, 0, 0]);
    expect(worst).toBeLessThanOrEqual(1e-9);
  }
});

test("重播一步一步走：籌碼與比較的數值和直接跳到那一天相同", async ({ page }) => {
  await mockShell(page, [synthetic("2330", 600, 250), scaled("2317", (i) => 1.001 ** i), synthetic("2303", 600, 250)]);
  await openChart(page, "2330");
  const [start, data] = [synthetic("2330", 600, 250).tail.at(-6)?.date as string, chips("2330", "institutional").columns];
  const [stepped, jumped] = await page.evaluate(
    async ([date, institutional]) => {
      const { port } = window.__demo;
      const settle = () => new Promise((r) => setTimeout(r, 120));
      port.setChips([{ kind: "institutional", series: "total", data: institutional as never }]);
      port.setReplay(date);
      await settle();
      for (let i = 0; i < 3; i++) port.stepReplay(1);
      await settle();
      const first = { state: port.getReplay(), chips: port.getRows("all").slice(-8).map((row) => row.chips) };
      port.setReplay(null);
      await settle();
      port.setReplay(first.state?.date ?? "");
      await settle();
      return [first, { state: port.getReplay(), chips: port.getRows("all").slice(-8).map((row) => row.chips) }];
    },
    [start, data] as const,
  );
  expect(stepped).toEqual(jumped);
  expect(stepped?.state?.date).not.toBe(LAST);
  expect(stepped?.chips.at(-1)).toMatchObject([{ kind: "institutional", values: { foreign: -1_800_000 } }]);
});
