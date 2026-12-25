/** 殼層的假 API：在 `chart_mock` 的 meta／分塊／線條之上補清單、版面、自選與系統端點。 */
import { expect, type BrowserContext, type Page } from "@playwright/test";

import type { AuthUser, Layout, SystemStatus, Watchlist } from "../../../src/data";
import { mockApi, synthetic, type Dataset, type Mock } from "../chart_mock";
import { alerts, chips, jobRuns, logs, marketCap, quotes, status, symbolList } from "./shell_fixtures";
import { PASSWORD, PORT, REAL_HEADER } from "../vite.config";

export interface ShellState {
  layouts: Map<string, Layout>;
  watchlists: Map<string, Watchlist>;
}

export interface ShellMock extends Mock, ShellState {
  status: SystemStatus;
  truncated: boolean;
  /** 跟著帳號的偏好（伺服器上那一份）。 */
  preferences: Map<string, unknown>;
  /** true：API 全部連不上。 */
  offline: boolean;
  /** 依序記錄系統端點的查詢字串與寫入的路徑。 */
  calls: string[];
}

export const datasets = (): Dataset[] => ["2330", "2317", "2303"].map((symbol) => synthetic(symbol, 600, 250));

export const OWNER: AuthUser = { user_id: "0b9f0a52-7c1e-4d7b-9a51-3f1c5f0f7a10", username: "owner", role: "admin" };

interface ShellOptions {
  /** 保留第一次開啟的提示卡（平常先標記為看過，免得擋住畫面與截圖）。 */
  firstRun?: boolean;
  user?: AuthUser;
}

/** 已經登入的看盤畫面。 */
export async function mockShell(page: Page, data: Dataset[] = datasets(), { firstRun = false, user = OWNER }: ShellOptions = {}): Promise<ShellMock> {
  const base = await mockApi(page, data);
  const mock: ShellMock = Object.assign(base, {
    layouts: new Map<string, Layout>(),
    watchlists: new Map<string, Watchlist>(),
    preferences: new Map<string, unknown>(firstRun ? [] : [["first_run", "done"]]),
    status: status("green"),
    truncated: false,
    offline: false,
    calls: [] as string[],
  });

  await page.route("**/api/v2/auth/me", (route) => route.fulfill({ json: user }));
  await page.route("**/api/v2/user/preferences/*", (route) => {
    const key = new URL(route.request().url()).pathname.split("/").at(-1) as string;
    if (route.request().method() === "PUT") mock.preferences.set(key, (route.request().postDataJSON() as { value: unknown }).value);
    return route.fulfill({ json: { key, value: mock.preferences.get(key) ?? null } });
  });
  await page.route("**/api/v2/symbols", (route) => route.fulfill({ json: symbolList() }));

  await page.route("**/api/v2/quotes?*", (route) => {
    const symbols = new URL(route.request().url()).searchParams.get("symbols")?.split(",") ?? [];
    mock.calls.push(`quotes ${symbols.join(",")}`);
    return route.fulfill({ json: quotes(symbols) });
  });
  await page.route("**/api/v2/chips/*", (route) => {
    const url = new URL(route.request().url());
    return route.fulfill({ json: chips(url.pathname.split("/").at(-1) ?? "", url.searchParams.get("kind") ?? "") });
  });
  await page.route("**/api/v2/universe/market-cap?*", (route) => route.fulfill({ json: marketCap() }));

  const collection = async <T extends { id: string }>(name: "layouts" | "watchlists", docs: Map<string, T>) => {
    await page.route(new RegExp(`/api/v2/user/${name}(/[^/?]+)?$`), async (route) => {
      const request = route.request();
      const id = new RegExp(`/${name}/([^/?]+)$`).exec(request.url())?.[1];
      const method = request.method();
      if (!id) return route.fulfill({ json: { [name]: [...docs.values()] } });
      if (method === "PUT") {
        const body = request.postDataJSON() as T;
        docs.set(id, body);
        mock.calls.push(`PUT ${name}`);
        return route.fulfill({ json: body });
      }
      if (method === "DELETE") {
        mock.calls.push(`DELETE ${name}`);
        return docs.delete(id) ? route.fulfill({ status: 204 }) : route.fulfill({ status: 404, json: { detail: "not found" } });
      }
      const doc = docs.get(id);
      return doc ? route.fulfill({ json: doc }) : route.fulfill({ status: 404, json: { detail: "not found" } });
    });
  };
  await collection("layouts", mock.layouts);
  await collection("watchlists", mock.watchlists);

  await page.route("**/api/v2/system/**", async (route) => {
    const url = new URL(route.request().url());
    const name = url.pathname.split("/").at(-1);
    mock.calls.push(`${name}${url.search}`);
    const body =
      name === "status" ? mock.status : name === "jobs" ? jobRuns() : name === "alerts" ? alerts() : logs(mock.truncated, url.searchParams.get("job"));
    return route.fulfill({ json: body });
  });

  // 最後註冊者優先：斷線時一律中止
  await page.route(/\/(api\/v2|serve)\//, (route) => (mock.offline ? route.abort("connectionrefused") : route.fallback()));
  return mock;
}

/** 以真實後端的帳號登入這個瀏覽器；帳號由 backend.py 建立。已經是這個人就沿用：重複登入會讓其他分頁的連線失效。 */
export async function signIn(context: BrowserContext, username = "owner"): Promise<AuthUser> {
  const headers = { [REAL_HEADER]: "1" };
  const auth = `http://127.0.0.1:${PORT}/api/v2/auth`;
  const current = await context.request.get(`${auth}/me`, { headers });
  if (current.ok()) {
    const user = (await current.json()) as AuthUser;
    if (user.username === username) return user;
  }
  const response = await context.request.post(`${auth}/login`, { headers, data: { username, password: PASSWORD } });
  expect(response.status()).toBe(200);
  return (await response.json()) as AuthUser;
}

/** 線條與通知改走真實後端（其餘仍用假 API）。offline 仍可切斷。 */
export async function useRealDrawings(page: Page): Promise<void> {
  await page.route(/\/api\/v2\/user\/(drawings|events)/, (route) =>
    route.continue({ headers: { ...route.request().headers(), [REAL_HEADER]: "1" } }),
  );
}

export const area = (page: Page) => page.getByTestId("chart-area");

export async function waitForChart(page: Page, symbol: string): Promise<void> {
  await expect(area(page)).toHaveAttribute("data-status", "ready");
  await expect(area(page)).toHaveAttribute("data-symbol", symbol);
}

export async function openShell(page: Page, symbol = "2330"): Promise<void> {
  await page.goto("/");
  await waitForChart(page, symbol);
}

/** 用搜尋框切換標的。 */
export async function switchTo(page: Page, query: string, symbol: string): Promise<void> {
  await page.getByRole("combobox", { name: "搜尋代碼或名稱" }).fill(query);
  await expect(page.getByRole("option").first()).toContainText(symbol);
  await page.keyboard.press("Enter");
  await waitForChart(page, symbol);
}

/** 以圖表容器的相對位置點擊（先移動，讓函式庫更新預覽）。 */
export async function clickAt(page: Page, fx: number, fy: number): Promise<void> {
  const box = await page.locator(".chart-area .chart").boundingBox();
  if (!box) throw new Error("找不到圖表容器");
  const [x, y] = [box.x + box.width * fx, box.y + box.height * fy];
  await page.mouse.move(x, y);
  await page.mouse.click(x, y);
}

/** 左側工具列（收藏列有同名的按鈕）。 */
export const toolRail = (page: Page) => page.getByRole("toolbar", { name: "繪圖工具" });

export async function drawTrendLine(page: Page, y = 0.2): Promise<void> {
  await toolRail(page).getByRole("button", { name: "趨勢線", exact: true }).click();
  await clickAt(page, 0.55, y);
  await clickAt(page, 0.8, y + 0.15);
  await openTab(page, "物件");
  await expect(page.getByRole("list", { name: "線條清單" }).getByRole("listitem")).not.toHaveCount(0);
}

/** 打開側欄的某一頁；已經開著就不動（再點一次會收合）。 */
export async function openTab(page: Page, name: "自選" | "指標" | "物件" | "資料"): Promise<void> {
  const tab = page.getByRole("tab", { name });
  if ((await tab.getAttribute("aria-selected")) !== "true") await tab.click();
}
/** 展開頂欄的版面選單。 */
export const openLayouts = (page: Page) => page.getByRole("button", { name: "版面", exact: true }).click();
export const drawingRows = (page: Page) => page.getByRole("list", { name: "線條清單" }).getByRole("listitem");
/** 清單每一列的主按鈕（點了即選取）；列上另有隱藏、鎖定、刪除。 */
export const drawingMain = (page: Page) => drawingRows(page).locator(".row-main");
/** 選取線條時的浮動樣式列。 */
export const styleBar = (page: Page) => page.getByTestId("style-bar");
export async function pickDash(page: Page, name: "實線" | "虛線" | "點線"): Promise<void> {
  await styleBar(page).getByRole("button", { name: /^線型/ }).click();
  await page.getByRole("menuitemradio", { name }).click();
}
