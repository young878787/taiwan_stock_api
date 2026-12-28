import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../../src/data/http";
import type { SystemStatus } from "../../../src/data/types/system";
import { createStatusPoller, type StatusState } from "../../../src/ui/state/status";
import { fakePage } from "../data/fake_page";
import { contractJson } from "../data/fixtures";

const sample = contractJson<SystemStatus>("examples/api/system_status/valid_yellow.json");

describe("系統狀態輪詢", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  function setup() {
    let answer: () => Promise<SystemStatus> = async () => sample;
    const states: StatusState[] = [];
    const poller = createStatusPoller({
      fetch: () => answer(),
      intervalMs: 1000,
      onChange: (state) => states.push(state),
    });
    return { poller, states, respond: (next: typeof answer) => (answer = next) };
  }

  it("成功後顯示狀態；下一次失敗立即換成連不上，不沿用舊燈號", async () => {
    const { poller, states, respond } = setup();
    poller.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(states.at(-1)).toMatchObject({ kind: "ok", status: { overall: "yellow" } });
    respond(async () => {
      throw new ApiError(0, "Failed to fetch", null);
    });
    await vi.advanceTimersByTimeAsync(1000);
    expect(states.at(-1)).toEqual({ kind: "offline", code: 0 });
    respond(async () => {
      throw new ApiError(503, "x", null);
    });
    await vi.advanceTimersByTimeAsync(1000);
    expect(states.at(-1)).toEqual({ kind: "offline", code: 503 });
    poller.stop();
  });

  it("伺服器沒回應：逾時視為連不上", async () => {
    const { poller, states, respond } = setup();
    respond(() => new Promise<SystemStatus>(() => {}));
    poller.start();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(states.at(-1)).toEqual({ kind: "offline", code: 0 });
    poller.stop();
  });

  it("較舊的回應晚到時忽略", async () => {
    const { poller, states, respond } = setup();
    let release: (s: SystemStatus) => void = () => {};
    respond(() => new Promise<SystemStatus>((resolve) => (release = resolve)));
    void poller.refresh();
    respond(async () => {
      throw new ApiError(0, "x", null);
    });
    await poller.refresh();
    release(sample);
    await vi.advanceTimersByTimeAsync(0);
    expect(states.at(-1)).toEqual({ kind: "offline", code: 0 });
  });

  it("太久沒成功更新（睡眠、背景節流）時，重新整理前先不顯示舊燈號", async () => {
    const { poller, states, respond } = setup();
    await poller.refresh();
    vi.setSystemTime(Date.now() + 60_000);
    respond(() => new Promise<SystemStatus>(() => {}));
    void poller.refresh();
    expect(states.at(-1)).toEqual({ kind: "loading" });
  });

  describe("自動檢查的次數", () => {
    let page: ReturnType<typeof fakePage>;
    beforeEach(() => (page = fakePage()));
    afterEach(() => page.restore());

    const counted = () => {
      const { poller, states, respond } = setup();
      const fetch = vi.fn(async () => sample);
      respond(fetch);
      return { poller, states, fetch };
    };

    it("隱藏 90 秒不查；回前景、網路恢復與定時同一輪只查一次，完成後重新起算", async () => {
      const { poller, fetch } = counted();
      poller.start();
      await vi.advanceTimersByTimeAsync(0);
      expect(fetch).toHaveBeenCalledTimes(1);
      page.show(false);
      await vi.advanceTimersByTimeAsync(90_000);
      expect(fetch).toHaveBeenCalledTimes(1);
      page.show(true);
      poller.check();
      poller.check();
      await vi.advanceTimersByTimeAsync(999);
      expect(fetch).toHaveBeenCalledTimes(2);
      await vi.advanceTimersByTimeAsync(1);
      expect(fetch).toHaveBeenCalledTimes(3);
      poller.stop();
      page.show(false);
      page.show(true);
      await vi.advanceTimersByTimeAsync(5000);
      expect(fetch).toHaveBeenCalledTimes(3);
    });

    it("進行中的那次早於網路恢復：失敗才再查一次", async () => {
      const { poller, states, fetch } = counted();
      let fail: (error: Error) => void = () => {};
      fetch.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
      poller.start();
      poller.check();
      poller.check();
      expect(fetch).toHaveBeenCalledTimes(1);
      fail(new ApiError(0, "x", null));
      await vi.advanceTimersByTimeAsync(0);
      expect(fetch).toHaveBeenCalledTimes(2);
      expect(states.map((s) => s.kind)).toEqual(["offline", "ok"]);
      poller.stop();
    });

    it("強制重查不等進行中的那一次", async () => {
      const { poller, fetch } = counted();
      fetch.mockImplementationOnce(() => new Promise(() => {}));
      poller.start();
      await poller.refresh();
      expect(fetch).toHaveBeenCalledTimes(2);
      poller.stop();
    });
  });
});
