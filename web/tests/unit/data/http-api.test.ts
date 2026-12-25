import { describe, expect, it, vi } from "vitest";
import { createApiClient } from "../../../src/data/api";
import { ApiError } from "../../../src/data/http";
import { contractJson } from "./fixtures";
import type { StrategySpecV2 } from "../../../src/data/types/backtest";
import type { Layout, Watchlist } from "../../../src/data/types/user";

interface Call {
  url: string;
  method: string;
  headers: Headers;
  body: unknown;
}

function stub(respond: (call: Call) => Response = () => Response.json({})) {
  const calls: Call[] = [];
  const fetchStub = async (input: RequestInfo | URL, init?: RequestInit) => {
    const call = {
      url: String(input),
      method: init?.method ?? "GET",
      headers: new Headers(init?.headers),
      body: init?.body ? (JSON.parse(String(init.body)) as unknown) : undefined,
    };
    calls.push(call);
    return respond(call);
  };
  return { calls, fetch: fetchStub as typeof fetch };
}

const watchlist = contractJson<Watchlist>("examples/api/watchlist/valid_core.json");
const layout = contractJson<Layout>("examples/api/layout/valid_default.json");
const spec = contractJson<StrategySpecV2>("examples/strategy_spec/valid_portfolio_full.json");

const JOB = "7e1d2c3b-4a5f-4e6d-8c7b-9a0f1e2d3c4b";

describe("API client 端點（§6.1）", () => {
  it("每個端點的方法、路徑與查詢字串", async () => {
    const { calls, fetch } = stub((call) => (call.url.endsWith("/metrics") ? new Response("m 1\n") : Response.json({})));
    const api = createApiClient({ fetch });

    await api.getSymbols();
    await api.getSymbolMeta("2330");
    await api.getChunk("/serve/bars/daily/2330.tail.9c1e5a7b.kbr");
    await api.getBars("2330", { start: "2026-01-01", end: "2026-12-18", adjust: "forward" });
    await api.getBarsKbr("2330");
    await api.getChips("2330", "margin", { start: "2026-01-01" });
    await api.getIndicatorCatalog();
    await api.computeIndicators({ symbol: "2330", indicators: [{ id: "sma", params: { n: 5 } }] });
    await api.getStrategies();
    await api.submitBacktest(spec);
    await api.listBacktests({ offset: 50, limit: 50 });
    await api.getBacktest(JOB);
    await api.getBacktestTrades(JOB, { symbol: "2330", limit: 5000 });
    await api.updateBacktest(JOB, { pinned: true });
    await api.cancelBacktest(JOB);
    await api.deleteBacktest(JOB);
    await api.listResearchReports();
    await api.getResearchReport("backtest_report.md");
    await api.listWatchlists();
    await api.getWatchlist(watchlist.id);
    await api.putWatchlist(watchlist);
    await api.deleteWatchlist(watchlist.id);
    await api.listLayouts();
    await api.getLayout(layout.id);
    await api.putLayout(layout);
    await api.deleteLayout(layout.id);
    await api.getDrawings("2330");
    await api.getDrawings("2330", 7);
    await api.postDrawingOps("2330", { client_id: watchlist.id, ops: [] as never });
    await api.getSystemStatus();
    await api.getSystemJobs({ since: "2026-12-01", state: "failed", job: "prices" });
    await api.getSystemAlerts({ open: true });
    await api.getSystemLogs({ run_id: "abc", category: "ingest", level: "ERROR", since: "2026-12-21T00:00:00+08:00", limit: 50 });
    expect(await api.getMetrics()).toBe("m 1\n");
    await api.getMe();
    await api.login({ username: "owner", password: "secret" });
    await api.logout();
    await api.changePassword({ current_password: "secret", new_password: "secret-2" });
    await api.getPreference("theme");
    await api.putPreference("theme", "dark");

    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /api/v2/symbols",
      "GET /api/v2/symbols/2330/meta",
      "GET /serve/bars/daily/2330.tail.9c1e5a7b.kbr",
      "GET /api/v2/bars/2330?interval=1d&start=2026-01-01&end=2026-12-18&adjust=forward&format=json",
      "GET /api/v2/bars/2330?interval=1d&format=kbr",
      "GET /api/v2/chips/2330?kind=margin&start=2026-01-01",
      "GET /api/v2/indicators",
      "POST /api/v2/indicators/compute",
      "GET /api/v2/strategies",
      "POST /api/v2/backtests",
      "GET /api/v2/backtests?offset=50&limit=50",
      `GET /api/v2/backtests/${JOB}`,
      `GET /api/v2/backtests/${JOB}/trades?symbol=2330&limit=5000`,
      `PATCH /api/v2/backtests/${JOB}`,
      `POST /api/v2/backtests/${JOB}/cancel`,
      `DELETE /api/v2/backtests/${JOB}`,
      "GET /api/v2/research/reports",
      "GET /api/v2/research/reports/backtest_report.md",
      "GET /api/v2/user/watchlists",
      `GET /api/v2/user/watchlists/${watchlist.id}`,
      `PUT /api/v2/user/watchlists/${watchlist.id}`,
      `DELETE /api/v2/user/watchlists/${watchlist.id}`,
      "GET /api/v2/user/layouts",
      `GET /api/v2/user/layouts/${layout.id}`,
      `PUT /api/v2/user/layouts/${layout.id}`,
      `DELETE /api/v2/user/layouts/${layout.id}`,
      "GET /api/v2/user/drawings/2330",
      "GET /api/v2/user/drawings/2330?since_rev=7",
      "POST /api/v2/user/drawings/2330/ops",
      "GET /api/v2/system/status",
      "GET /api/v2/system/jobs?since=2026-12-01&state=failed&job=prices",
      "GET /api/v2/system/alerts?open=true",
      "GET /api/v2/system/logs?run_id=abc&category=ingest&level=ERROR&since=2026-12-21T00%3A00%3A00%2B08%3A00&limit=50",
      "GET /metrics",
      "GET /api/v2/auth/me",
      "POST /api/v2/auth/login",
      "POST /api/v2/auth/logout",
      "POST /api/v2/auth/password",
      "GET /api/v2/user/preferences/theme",
      "PUT /api/v2/user/preferences/theme",
    ]);
    expect(calls.at(-1)?.body).toEqual({ value: "dark" });
    const saved = calls.find((c) => c.method === "PUT");
    expect(saved?.body).toEqual(watchlist);
    expect(saved?.headers.get("content-type")).toBe("application/json");
  });

  it("baseUrl 可注入（尾端斜線不重複），路徑參數會編碼", async () => {
    const { calls, fetch } = stub();
    const api = createApiClient({ baseUrl: "http://127.0.0.1:8000/", fetch });
    await api.getResearchReport("a/b?c");
    expect(calls[0]?.url).toBe("http://127.0.0.1:8000/api/v2/research/reports/a%2Fb%3Fc");
  });

  it("標明這一頁代表誰；收到 401 通知登入已失效，其他錯誤不通知", async () => {
    let status = 200;
    const { calls, fetch } = stub(() => Response.json({ detail: "x" }, { status }));
    const onSignedOut = vi.fn();
    await createApiClient({ fetch }).getSystemStatus();
    const api = createApiClient({ fetch, userId: "u-1", onSignedOut });
    await api.getSystemStatus();
    expect(calls.map((c) => c.headers.get("x-kstock-user"))).toEqual([null, "u-1"]);
    status = 403;
    await expect(api.getSystemStatus()).rejects.toThrow(ApiError);
    expect(onSignedOut).not.toHaveBeenCalled();
    status = 401;
    await expect(api.getSystemStatus()).rejects.toThrow(ApiError);
    expect(onSignedOut).toHaveBeenCalledOnce();
  });

  it("分塊 URL 只接受 /serve/ 下的合法檔名（避免打到別處）", async () => {
    const { calls, fetch } = stub();
    const api = createApiClient({ fetch });
    for (const url of ["https://example.com/x.kbr", "/serve/../api/v2/x", "//example.com/serve/bars/daily/2330.tail.9c1e5a7b.kbr"]) {
      await expect(api.getChunk(url)).rejects.toThrow(/分塊/);
    }
    expect(calls).toEqual([]);
  });
});

describe("離開頁面時的寫入", () => {
  it("PUT／DELETE 帶 keepalive（重整時不被取消）；本體超過瀏覽器上限則不帶", async () => {
    const inits: RequestInit[] = [];
    const api = createApiClient({
      fetch: (async (_input: RequestInfo | URL, init?: RequestInit) => {
        inits.push(init as RequestInit);
        return Response.json({});
      }) as typeof fetch,
    });
    await api.getSymbols();
    await api.putLayout(layout);
    await api.deleteLayout(layout.id);
    await api.putWatchlist({ ...watchlist, name: "長".repeat(30_000) });
    await api.postDrawingOps("2330", { client_id: watchlist.id, ops: [] as never }); // 可重送
    await api.submitBacktest(spec); // 不可重送的 POST 不帶
    expect(inits.map((i) => i.keepalive ?? false)).toEqual([false, true, true, false, true, false]);
  });
});

describe("條件請求", () => {
  it("帶 If-None-Match；304 回 notModified，200 回資料與 ETag", async () => {
    const { calls, fetch } = stub((call) =>
      call.headers.get("if-none-match") === '"v1"'
        ? new Response(null, { status: 304 })
        : Response.json({ symbol: "2330" }, { headers: { ETag: '"v1"' } }),
    );
    const api = createApiClient({ fetch });
    expect(await api.getSymbolMeta("2330")).toEqual({ notModified: false, data: { symbol: "2330" }, etag: '"v1"' });
    expect(await api.getSymbolMeta("2330", { etag: '"v1"' })).toEqual({ notModified: true });
    expect(calls[1]?.headers.get("if-none-match")).toBe('"v1"');
  });
});

describe("錯誤統一為 ApiError", () => {
  const failing = async (respond: () => Response) => {
    const api = createApiClient({ fetch: stub(respond).fetch });
    return api.getSystemStatus().then(
      () => Promise.reject(new Error("應該失敗")),
      (error: unknown) => error as ApiError,
    );
  };

  it("讀 detail 與 X-Request-ID", async () => {
    const error = await failing(() => Response.json({ detail: "找不到" }, { status: 404, headers: { "X-Request-ID": "req-9" } }));
    expect(error).toBeInstanceOf(ApiError);
    expect({ status: error.status, detail: error.detail, requestId: error.requestId }).toEqual({
      status: 404,
      detail: "找不到",
      requestId: "req-9",
    });
  });

  it("422 的 detail 陣列原樣保留；沒有標頭時取 body.request_id", async () => {
    const detail = [{ loc: ["body", "params"], msg: "fast < slow" }];
    const error = await failing(() => Response.json({ detail, request_id: "req-b" }, { status: 422 }));
    expect([error.detail, error.requestId]).toEqual([detail, "req-b"]);
  });

  it("非 JSON 的錯誤頁（反向代理 502）也能轉成 ApiError", async () => {
    const error = await failing(() => new Response("<html>bad gateway</html>", { status: 502 }));
    expect([error.status, error.detail, error.requestId]).toEqual([502, "<html>bad gateway</html>", null]);
  });

  it("200 但不是 JSON", async () => {
    const error = await failing(() => new Response("<html>"));
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(200);
  });

  it("連不上時 status 0", async () => {
    const error = await failing(() => {
      throw new TypeError("fetch failed");
    });
    expect([error.status, error.detail]).toEqual([0, "fetch failed"]);
  });

  it("取消不包成 ApiError", async () => {
    const controller = new AbortController();
    controller.abort();
    const api = createApiClient({
      fetch: (async (_input, init) => {
        init?.signal?.throwIfAborted();
        return Response.json({});
      }) as typeof fetch,
    });
    await expect(api.getSystemStatus(controller.signal)).rejects.toHaveProperty("name", "AbortError");
  });
});
