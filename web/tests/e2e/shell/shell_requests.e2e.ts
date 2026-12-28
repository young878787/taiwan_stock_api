/** 背景請求的次數：隱藏時不輪詢，回前景、網路恢復與資料換版合併，同一份資料只讀一次。 */
import { expect, test, type Page } from "@playwright/test";

import { area, mockShell, openShell, waitForChart, type ShellMock } from "./shell_mock";

/** 路由樣板 → 次數；讀出後歸零。 */
function countRequests(page: Page) {
  let seen: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (/^\/(api|serve)\//.test(url.pathname)) seen.push(`${request.method()} ${url.pathname}${url.searchParams.has("kind") ? `?${url.searchParams.toString()}` : ""}`);
  });
  return {
    /** 走完畫面上的短計時器，並等到不再有新的請求（networkidle 只在載入時有效）。 */
    async settle(): Promise<void> {
      let before = -1;
      while (before !== seen.length) {
        before = seen.length;
        await page.clock.runFor(500);
        await page.waitForTimeout(300);
      }
    },
    take(): string[] {
      const taken = seen;
      seen = [];
      return taken.sort();
    },
  };
}

const show = (page: Page, visible: boolean, online = false) =>
  page.evaluate(
    ([state, back]) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
      document.dispatchEvent(new Event("visibilitychange"));
      if (back) window.dispatchEvent(new Event("online"));
    },
    [visible ? "visible" : "hidden", online] as const,
  );

const matching = (requests: string[], part: string) => requests.filter((r) => r.includes(part));

const ID = "0b7c4d0e-5a51-4c0e-9d3a-3f0f5a6b7c8d";
const updated_at = "2026-12-18T00:00:00.000Z";
/** 有比較圖、籌碼副圖與自選清單的版面。 */
function presetBusy(mock: ShellMock): void {
  mock.layouts.set(ID, {
    schema_version: 1, id: ID, name: "測試", interval: "1d", adjust: "none", indicators: [], updated_at,
    price_scale: "percent", compare: [{ symbol: "2317", color: "#4c6ef5" }], chips: [{ kind: "institutional", series: "total" }],
  });
  mock.watchlists.set(ID, { id: ID, name: "自選", symbols: ["2330", "2317", "2303"], updated_at });
}

async function openBusy(page: Page) {
  await page.clock.install();
  const mock = await mockShell(page);
  presetBusy(mock);
  const requests = countRequests(page);
  await openShell(page);
  await expect(page.getByTestId("compare-2317")).toContainText("%");
  await requests.settle();
  return { mock, requests };
}

test("隱藏 90 秒沒有自動請求；回前景與網路恢復同時發生只查一次狀態", async ({ page }) => {
  const { mock, requests } = await openBusy(page);
  const opened = requests.take();
  expect(matching(opened, "/system/status")).toHaveLength(1);
  expect(new Set(opened).size).toBe(opened.length); // 開頁沒有重複的讀取

  await show(page, false);
  await page.clock.runFor(90_000);
  await requests.settle();
  expect(requests.take()).toEqual([]);

  await show(page, true, true);
  await requests.settle();
  const back = requests.take();
  expect(matching(back, "/system/status")).toHaveLength(1);
  expect(matching(back, "/api/v2/quotes")).toHaveLength(1);
  expect(back.filter((r) => /\/meta|\/chips|\/serve\/|\/symbols$/.test(r))).toEqual([]);
  expect(mock.pageErrors).toEqual([]);
});

test("斷線後恢復兼換版：每一份資料只重讀一次", async ({ page }) => {
  const { mock, requests } = await openBusy(page);
  mock.offline = true;
  await page.clock.runFor(31_000);
  await expect(page.getByTestId("status-light")).toContainText("無法連線到伺服器");

  mock.status = { ...mock.status, data_version: "2099-01-02+00000002" };
  mock.offline = false;
  requests.take();
  await show(page, false);
  await show(page, true, true);
  await expect(page.getByTestId("status-light")).toHaveText("系統正常");
  await requests.settle();
  const back = requests.take();
  for (const path of ["/system/status", "/api/v2/quotes", "/symbols/2330/meta", "/symbols/2317/meta", "GET /api/v2/symbols"])
    expect(back.filter((r) => r.endsWith(path)), path).toHaveLength(1);
  expect(matching(back, "/chips/2330?kind=institutional").length).toBeGreaterThan(0);
  expect(new Set(back).size).toBe(back.length);
  await waitForChart(page, "2330");
});

test("從系統頁開始：比較圖與籌碼等切到看盤頁才讀；離開後換版，切回來才補讀一次", async ({ page }) => {
  await page.addInitScript(() => (location.hash = "#/system"));
  await page.clock.install();
  const mock = await mockShell(page);
  presetBusy(mock);
  const requests = countRequests(page);
  await page.goto("/#/system");
  await expect(page.getByRole("heading", { name: "總覽" })).toBeVisible();
  await requests.settle();
  expect(requests.take().filter((r) => /2317|\/chips\/|\/market-cap|\/live\//.test(r))).toEqual([]);

  await page.getByRole("link", { name: "看盤" }).click();
  await expect(area(page)).toBeVisible();
  await expect(page.getByTestId("compare-2317")).toContainText("%");
  await requests.settle();
  requests.take();

  await page.getByRole("link", { name: "系統" }).first().click();
  mock.status = { ...mock.status, data_version: "2099-01-02+00000002" };
  await page.clock.runFor(31_000);
  await requests.settle();
  expect(requests.take().filter((r) => /\/meta|\/chips\//.test(r))).toEqual([]);
  await page.getByRole("link", { name: "看盤" }).click();
  await requests.settle();
  const back = requests.take();
  expect(matching(back, "/symbols/2330/meta")).toHaveLength(1);
  expect(matching(back, "/symbols/2317/meta")).toHaveLength(1);
  expect(mock.pageErrors).toEqual([]);
});
