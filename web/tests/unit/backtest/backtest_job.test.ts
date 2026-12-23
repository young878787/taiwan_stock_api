import { describe, expect, it } from "vitest";

import { describeError, runBacktest } from "../../../src/backtest/job";
import { ApiError, type BacktestJob } from "../../../src/data";
import { job, RESULT, SPEC } from "./backtest_support";

function fakeApi(replies: (BacktestJob | Error)[]) {
  const calls: string[] = [];
  const next = (name: string) => {
    calls.push(name);
    const reply = replies.shift();
    if (!reply) throw new Error("沒有更多回應");
    return reply instanceof Error ? Promise.reject(reply) : Promise.resolve(reply);
  };
  return { calls, api: { submitBacktest: () => next("submit"), getBacktest: () => next("get") } };
}

const run = (replies: (BacktestJob | Error)[], signal = new AbortController().signal) => {
  const { api, calls } = fakeApi(replies);
  const states: string[] = [];
  const done = runBacktest(api, SPEC, { signal, onUpdate: (j) => states.push(j.state), sleep: async () => {} });
  return { done, states, calls };
};

describe("runBacktest", () => {
  it("送出後輪詢到完成", async () => {
    const { done, states, calls } = run([job("queued"), job("running"), job("done", { result: RESULT })]);
    expect((await done).result).toEqual(RESULT);
    expect(states).toEqual(["queued", "running", "done"]);
    expect(calls).toEqual(["submit", "get", "get"]);
  });

  it("failed 也是終態", async () => {
    const failed = job("failed", { error: { error_type: "no_data", message: "沒有資料" } });
    const { done } = run([job("queued"), failed]);
    expect(await done).toEqual(failed);
  });

  it("輪詢遇到暫時性錯誤會重試，連續太多次才放棄", async () => {
    const down = new ApiError(0, "連不上", null);
    const ok = run([job("queued"), down, new ApiError(502, "bad gateway", null), job("done", { result: RESULT })]);
    expect((await ok.done).state).toBe("done");
    const gone = run([job("queued"), down, down, down, down, down, down]);
    await expect(gone.done).rejects.toBe(down);
  });

  it("4xx 不重試", async () => {
    const missing = new ApiError(404, "查無資料", null);
    const { done, calls } = run([job("queued"), missing, job("done", { result: RESULT })]);
    await expect(done).rejects.toBe(missing);
    expect(calls).toHaveLength(2);
  });

  it("取消後不再輪詢", async () => {
    const controller = new AbortController();
    const { api, calls } = fakeApi([job("queued"), job("running")]);
    const done = runBacktest(api, SPEC, { signal: controller.signal, onUpdate: () => controller.abort(), intervalMs: 10_000 });
    await expect(done).rejects.toMatchObject({ name: "AbortError" });
    expect(calls).toEqual(["submit"]);
  });
});

it.each([
  [new ApiError(429, "回測佇列已滿（上限 8 件）", null), "回測佇列已滿（上限 8 件）"],
  [new ApiError(503, "尚無日K資料", null), "尚無日K資料"],
  [new ApiError(0, "Failed to fetch", null), "連不上伺服器"],
  [new ApiError(401, "缺少 token", null), "未授權"],
  [new ApiError(500, "Internal Server Error", "req-9"), "req-9"],
])("describeError：%s", (error, expected) => {
  expect(describeError(error)).toContain(expected);
});
