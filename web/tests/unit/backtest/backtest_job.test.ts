import { describe, expect, it } from "vitest";

import { describeProgress, followJob } from "../../../src/backtest/job";
import { ApiError, describeError, type BacktestJob } from "../../../src/data";
import { fakePage } from "../data/fake_page";
import { job, RESULT } from "./backtest_support";

function fakeApi(replies: (BacktestJob | Error)[]) {
  const calls: string[] = [];
  const next = (name: string) => {
    calls.push(name);
    const reply = replies.shift();
    if (!reply) throw new Error("沒有更多回應");
    return reply instanceof Error ? Promise.reject(reply) : Promise.resolve(reply);
  };
  return { calls, submit: () => next("submit"), api: { getBacktest: () => next("get") } };
}

const run = (replies: (BacktestJob | Error)[], signal = new AbortController().signal) => {
  const { api, submit, calls } = fakeApi(replies);
  const states: string[] = [];
  const done = followJob(api, submit, { signal, onUpdate: (j) => states.push(j.state), sleep: async () => {} });
  return { done, states, calls };
};

describe("followJob", () => {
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

  it("分頁隱藏時不問進度，回前景才補讀；隱藏中也能取消", async () => {
    const page = fakePage();
    try {
      page.show(false);
      const { done, calls } = run([job("queued"), job("done", { result: RESULT })]);
      await new Promise((resolve) => setTimeout(resolve));
      expect(calls).toEqual(["submit"]);
      page.show(true);
      expect((await done).state).toBe("done");
      page.show(false);
      const controller = new AbortController();
      const stopped = run([job("queued")], controller.signal);
      await new Promise((resolve) => setTimeout(resolve));
      controller.abort();
      await expect(stopped.done).rejects.toMatchObject({ name: "AbortError" });
      expect(stopped.calls).toEqual(["submit"]);
    } finally {
      page.restore();
    }
  });

  it("取消後不再輪詢", async () => {
    const controller = new AbortController();
    const { api, submit, calls } = fakeApi([job("queued"), job("running")]);
    const done = followJob(api, submit, { signal: controller.signal, onUpdate: () => controller.abort(), intervalMs: 10_000 });
    await expect(done).rejects.toMatchObject({ name: "AbortError" });
    expect(calls).toEqual(["submit"]);
  });
});

it.each([
  [new ApiError(429, "回測佇列已滿（上限 8 件）", null), "回測佇列已滿（上限 8 件）"],
  [new ApiError(503, "尚無日K資料", null), "尚無日K資料"],
  [new ApiError(0, "Failed to fetch", null), "連不上伺服器"],
  [new ApiError(401, "請先登入", null), "登入已失效"],
  [new ApiError(500, "Internal Server Error", "req-9"), "req-9"],
])("describeError：%s", (error, expected) => {
  expect(describeError(error)).toContain(expected);
});

it("進行中的說明：排隊位置、準備資料、進度", () => {
  expect(describeProgress(null)).toContain("送出中");
  expect(describeProgress(job("queued", { queue_position: 2 }))).toContain("前面還有 2 件");
  expect(describeProgress(job("queued"))).toContain("下一件");
  expect(describeProgress(job("running"))).toContain("準備資料");
  expect(describeProgress(job("running", { progress: { done: 1200, total: 5000, label: "搜尋參數" } }))).toBe("搜尋參數（1,200／5,000）");
});
