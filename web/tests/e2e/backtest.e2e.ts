/** 回測頁：表單驗證、送出與輪詢、結果呈現、K 線標記、研究報告的安全呈現。 */
import { expect, test, type Page } from "@playwright/test";

import type { BacktestJob, BacktestResult, StrategiesResponse, StrategySpec } from "../../src/data";
import { mockApi, synthetic, type Dataset, type Mock } from "./chart_mock";

const DATA: Dataset = synthetic("2330", 600, 250);
const BARS = [...DATA.hist, ...DATA.tail];
const PERIOD = BARS.slice(100, 500);
const JOB_ID = "44444444-4444-4444-8444-444444444444";

const period = (value: number) => ({ type: "integer", minimum: 1, maximum: 500, default: value });
const STRATEGIES: StrategiesResponse = {
  schema_version: 1,
  templates: [
    {
      id: "ema_cross",
      title: "EMA 交叉",
      description: "EMA(fast) > EMA(slow) 時持有",
      params_schema: {
        type: "object",
        properties: { fast: period(12), slow: period(26) },
        "x-constraints": [["fast", "<", "slow"]],
      },
    },
    {
      id: "breakout",
      title: "通道突破",
      description: "收盤價突破前高進場",
      params_schema: { type: "object", properties: { entry_n: period(20), exit_n: period(10) } },
    },
  ],
};

const metrics = (total: number) => ({
  total_return: total,
  annual_return: total / 2,
  sharpe: 0.42,
  max_drawdown: 0.23,
  volatility: 0.31,
  trade_count: 3,
  win_rate: 0.49,
  exposure: 0.5,
});

interface Variant {
  benchmark?: boolean;
  /** false＝舊版結果（沒有買進持有欄位）。 */
  held?: boolean;
  /** false＝正本沒有任何復權事件資料。 */
  adjusted?: boolean;
}

function result({ benchmark = true, held = true, adjusted = true }: Variant = {}): BacktestResult {
  const dates = PERIOD.map((b) => b.date);
  const first = PERIOD[0]?.close as number;
  const curve = (scale: number) => PERIOD.map((b) => 1 + (b.close / first - 1) * scale);
  const trade = (from: number, to: number | null) => ({
    entry_date: PERIOD[from]?.date as string,
    entry_price_raw: PERIOD[from]?.close as number,
    exit_date: to === null ? null : (PERIOD[to]?.date as string),
    exit_price_raw: (PERIOD[to ?? PERIOD.length - 1] as { close: number }).close,
    holding_days: (to ?? PERIOD.length - 1) - from,
    return_gross: 0.031,
    return_net: 0.025,
    status: to === null ? ("open" as const) : ("closed" as const),
  });
  return {
    schema_version: 1,
    data_version: "2008-01-01+0123abcd",
    spec_hash: "c".repeat(64),
    symbol: "2330",
    category: "stock",
    period: { start: dates[0] as string, end: dates[dates.length - 1] as string, bars: dates.length },
    conventions: {
      execution: "signal_t_close_effective_t1",
      returns: adjusted ? "backward_adjusted_total_return" : "unadjusted_price_return",
      benchmark: benchmark ? "taiex_total_return" : "unavailable",
      direction: "long_only",
    },
    costs_applied: [
      { effective_from: "2017-04-28", effective_to: null, commission_rate: 0.001425, sell_tax_rate: 0.003, slippage_bps: 0, status: "enacted" },
    ],
    metrics: {
      net: metrics(0.1234),
      gross: metrics(0.1501),
      ...(held && { buy_and_hold: { ...metrics(0.4567), trade_count: 1, exposure: 1 } }),
      benchmark: benchmark ? metrics(0.0801) : null,
      excess_annual_return_net: benchmark ? 0.0216 : null,
    },
    equity: {
      date: dates,
      net: curve(0.8),
      gross: curve(0.9),
      ...(held && { buy_and_hold: curve(1.6) }),
      benchmark: benchmark ? curve(0.5) : dates.map(() => null),
    },
    trades: [trade(20, 60), trade(200, 260), trade(350, null)],
    limitations: ["漲跌停無法成交未建模。", ...(benchmark ? [] : ["基準從缺：正本沒有 TAIEX 報酬指數資料。"])],
  };
}

const REPORT = `# 因子回測報告

| 投組 | 年化 |
|---|---|
| A | +6.7% |

<img src=x onerror="window.__xss = 1">
[連結](javascript:alert(1))
`;

interface Server {
  mock: Mock;
  submitted: StrategySpec[];
}

async function serve(page: Page, replies: Partial<BacktestJob>[], postError?: { status: number; detail: unknown }): Promise<Server> {
  const mock = await mockApi(page, [DATA]);
  const submitted: StrategySpec[] = [];
  const reply = (state: BacktestJob["state"], extra: Partial<BacktestJob> = {}) => ({
    job_id: JOB_ID,
    state,
    spec: submitted.at(-1),
    ...extra,
  });
  await page.route("**/api/v2/strategies", (route) => route.fulfill({ json: STRATEGIES }));
  await page.route("**/api/v2/backtests", (route) => {
    submitted.push(route.request().postDataJSON() as StrategySpec);
    if (postError) return route.fulfill({ status: postError.status, json: { detail: postError.detail } });
    return route.fulfill({ status: 202, json: reply("queued") });
  });
  await page.route(`**/api/v2/backtests/${JOB_ID}`, (route) => {
    const next = replies.length > 1 ? replies.shift() : replies[0];
    return route.fulfill({ json: reply("running", next) });
  });
  await page.route("**/api/v2/research/reports", (route) =>
    route.fulfill({
      json: {
        reports: [
          { name: "backtest_report.md", title: "因子回測報告", kind: "backtest_report", updated_at: "2026-09-12T21:57:15+08:00", trades: [] },
        ],
      },
    }),
  );
  await page.route("**/api/v2/research/reports/backtest_report.md", (route) =>
    route.fulfill({ json: { name: "backtest_report.md", markdown: REPORT, trades: ["trades_a.csv"] } }),
  );
  await page.route("**/api/v2/research/reports/backtest_report.md/trades/trades_a.csv", (route) =>
    route.fulfill({ body: "symbol,status\n2330,closed\n", contentType: "text/csv" }),
  );
  return { mock, submitted };
}

async function fill(page: Page): Promise<void> {
  await page.goto("/backtest-demo.html?symbol=2330&poll=20");
  await page.getByLabel("起始日").fill(PERIOD[0]?.date as string);
  await page.getByLabel("結束日").fill(PERIOD[PERIOD.length - 1]?.date as string);
}

const submit = (page: Page) => page.getByRole("button", { name: "執行回測" }).click();

test("表單由模板產生，前端先擋下不合法參數", async ({ page }) => {
  const { submitted } = await serve(page, [{ state: "done", result: result() }]);
  await fill(page);
  await expect(page.getByLabel("快線根數")).toHaveValue("12");
  await page.getByLabel("快線根數").fill("30");
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText("快線根數須小於慢線根數");
  expect(submitted).toHaveLength(0);

  await page.getByLabel("策略模板").selectOption("breakout");
  await expect(page.getByLabel("進場回看根數")).toHaveValue("20");
  await expect(page.getByLabel("快線根數")).toHaveCount(0);
});

test("送出、輪詢、結果呈現與 K 線標記", async ({ page }) => {
  const { mock, submitted } = await serve(page, [{ state: "running" }, { state: "done", result: result() }]);
  await fill(page);
  await page.getByLabel("單邊滑價").fill("5");
  await submit(page);

  await expect(page.getByRole("heading", { name: "2330（股票）回測結果" })).toBeVisible();
  expect(submitted[0]).toMatchObject({
    template: "ema_cross",
    params: { fast: 12, slow: 26 },
    symbol: "2330",
    cost: { category_override: null, slippage_bps: 5 },
  });
  const limitations = page.getByRole("region", { name: "限制事項" });
  await expect(limitations.getByText("漲跌停無法成交未建模。")).toBeVisible();
  const row = page.getByRole("row", { name: /^總報酬/ });
  await expect(row).toContainText("+12.34%");
  await expect(row).toContainText("+15.01%");
  await expect(row).toContainText("+8.01%");
  await expect(row).toContainText("+45.67%");
  await expect(page.getByRole("columnheader", { name: "買進持有（同標的）" })).toBeVisible();
  await expect(page.getByRole("region", { name: "績效" })).toContainText("期末不賣出");
  // 主數字仍是策略淨績效
  await expect(page.locator(".bt-headline")).not.toContainText("+45.67%");
  await expect(page.getByText("+2.16 個百分點")).toBeVisible();
  await expect(page.getByText("樣本不足一年")).toHaveCount(0);
  await page.getByText("指標定義").click();
  await expect(page.getByText("不是逐筆交易的勝率")).toBeVisible();

  const chart = page.getByRole("img", { name: /淨值曲線/ });
  await expect(chart.locator("path.bt-line")).toHaveCount(4);
  await expect(page.locator(".bt-legend")).toContainText("買進持有（同標的）");
  // 不只靠顏色：買進持有的線型與其他三條都不同，圖例色塊同樣是點線
  const dash = (selector: string) => page.locator(selector).evaluate((el) => getComputedStyle(el).strokeDasharray);
  const others = await Promise.all(["net", "gross", "benchmark"].map((key) => dash(`path.bt-line-${key}`)));
  expect(others).not.toContain(await dash("path.bt-line-buy_and_hold"));
  await expect(page.locator(".bt-legend .bt-key-buy_and_hold")).toHaveCSS("border-top-style", "dotted");
  await chart.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(page.locator(".bt-tooltip")).toContainText(PERIOD[PERIOD.length - 2]?.date as string);
  await expect(page.locator(".bt-tooltip")).toContainText("買進持有（同標的）");
  // 靠右的日期：提示框要跟著十字線到右半邊
  const tip = await page.locator(".bt-tooltip").boundingBox();
  const plot = await chart.boundingBox();
  expect(tip?.x).toBeGreaterThan((plot?.x ?? 0) + (plot?.width ?? 0) / 2);

  await expect(page.getByRole("region", { name: "交易明細" }).getByRole("row")).toHaveCount(4);
  await expect(page.getByText("持倉中（以最後收盤標記")).toBeVisible();
  await expect(page.getByRole("region", { name: "交易明細" })).toContainText("復權含息價");

  // 三筆交易＝3 個進場點＋2 個出場點（持倉中沒有出場點）
  await expect.poll(() => page.evaluate(() => window.__backtest.port?.getMarkerViews().length)).toBe(5);
  const markers = await page.evaluate(() => window.__backtest.port?.getMarkerViews() ?? []);
  expect(markers.map((m) => [m.date, m.kind, m.displayPrice])).toContainEqual([
    PERIOD[20]?.date,
    "entry",
    PERIOD[20]?.close,
  ]);
  const last = await page.evaluate(() => window.__backtest.port?.getBars().at(-1)?.date);
  expect(last).toBe(PERIOD[PERIOD.length - 1]?.date);
  expect(markers.every((m) => m.x !== null && m.y !== null)).toBe(true);
  await page.screenshot({ path: "test-results/backtest-result.png", fullPage: true });
  expect(mock.pageErrors).toEqual([]);
});

test("基準從缺時明講，不畫基準線", async ({ page }) => {
  await serve(page, [{ state: "done", result: result({ benchmark: false }) }]);
  await fill(page);
  await submit(page);
  await expect(page.getByText("基準從缺（原因見限制事項）")).toBeVisible();
  await expect(page.locator("path.bt-line")).toHaveCount(3);
  await expect(page.locator("path.bt-line-benchmark")).toHaveCount(0);
  await page.goto("/backtest-demo.html?theme=dark&symbol=2330&poll=20");
  await expect(page.locator(".bt-root")).toHaveAttribute("data-theme", "dark");
});

test("沒有復權事件資料時不得宣稱含息", async ({ page }) => {
  await serve(page, [{ state: "done", result: result({ adjusted: false, benchmark: false }) }]);
  await fill(page);
  await submit(page);
  const trades = page.getByRole("region", { name: "交易明細" });
  await expect(trades).toContainText("未含息");
  await expect(trades).not.toContainText("復權含息");
  await expect(page.getByRole("region", { name: "成本與口徑" })).toContainText("未含息");
  await expect(page.getByRole("region", { name: "成本與口徑" })).not.toContainText("含息價");
});

test("舊版結果沒有買進持有：不出欄、不畫線、不出錯", async ({ page }) => {
  const { mock } = await serve(page, [{ state: "done", result: result({ held: false }) }]);
  await fill(page);
  await submit(page);
  await expect(page.getByRole("region", { name: "績效" })).toBeVisible();
  await expect(page.locator("path.bt-line")).toHaveCount(3);
  await expect(page.locator(".bt-result")).not.toContainText("買進持有");
  await expect(page.getByRole("row", { name: /^總報酬/ }).getByRole("cell")).toHaveCount(3);
  await page.getByText("資料表（每月最後交易日的淨值）").click();
  await expect(page.getByRole("columnheader", { name: "TAIEX 報酬指數", exact: true })).toBeVisible();
  expect(mock.pageErrors).toEqual([]);
});

test("窄螢幕：整頁不橫向溢出，提示框留在畫面內", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await serve(page, [{ state: "done", result: result() }]);
  await fill(page);
  await submit(page);
  const chart = page.getByRole("img", { name: /淨值曲線/ });
  await expect(chart.locator("path.bt-line")).toHaveCount(4);
  await page.getByText("資料表（每月最後交易日的淨值）").click();
  await chart.scrollIntoViewIfNeeded();
  const box = await chart.boundingBox();
  if (!box) throw new Error("圖表沒有版面");
  expect(box.x + box.width).toBeLessThanOrEqual(360);
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  for (const at of [0.2, 0.45, 0.5, 0.55, 0.95]) {
    await page.mouse.move(box.x + box.width * at, box.y + 40);
    const tip = await page.locator(".bt-tooltip").boundingBox();
    expect(tip?.x, `指標在 ${at}`).toBeGreaterThanOrEqual(0);
    expect((tip?.x ?? 0) + (tip?.width ?? 0), `指標在 ${at}`).toBeLessThanOrEqual(360);
    expect(await overflow(), `指標在 ${at}`).toBeLessThanOrEqual(0);
  }
  await page.screenshot({ path: "test-results/backtest-narrow.png", fullPage: true });
});

test("伺服器的 422 顯示在欄位；失敗的工作顯示訊息", async ({ page }) => {
  await serve(page, [], { status: 422, detail: [{ loc: ["body", "start"], msg: "起始日早於成本表起日", type: "value_error" }] });
  await fill(page);
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText("起始日早於成本表起日");

  await page.unrouteAll();
  await serve(page, [{ state: "failed", error: { error_type: "no_data", message: "正本沒有 2330 的日K資料" } }]);
  await submit(page);
  await expect(page.getByRole("alert")).toHaveText("回測失敗：正本沒有 2330 的日K資料");
});

test("研究報告唯讀呈現：HTML 與連結只是文字", async ({ page }) => {
  await serve(page, []);
  await page.goto("/backtest-demo.html");
  await page.getByRole("button", { name: "研究報告" }).click();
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
