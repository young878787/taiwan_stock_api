import { signal } from "@preact/signals";
import { describe, expect, it, vi } from "vitest";

import type { LoadState } from "../../../src/ui/workspace/controller";
import { createRefresh } from "../../../src/ui/workspace/refresh";

const [V1, V2] = ["2026-12-17+00000001", "2026-12-18+00000002"];

function setup(page = true) {
  const active = signal(page);
  const load = signal<LoadState>({ kind: "ready" });
  const calls: string[] = [];
  const note = (name: string) => vi.fn(() => void calls.push(name));
  const settle = vi.fn<(version: string | null, resumed: boolean) => void>();
  const refresh = createRefresh({
    active,
    renew: note("renew"),
    quotes: { settle },
    extras: { refresh: note("extras") },
    intraday: { refresh: note("intraday") },
    chart: { load, reopen: note("chart") },
  });
  refresh.start();
  const taken = () => calls.splice(0);
  return { active, load, refresh, settle, taken };
}

describe("看盤頁資料的重讀時機", () => {
  it("恢復兼換版：每種資料只重讀一次，且不加入先前的請求", () => {
    const { refresh, settle, taken } = setup();
    expect(refresh.settled(V1, false)).toBe(false);
    expect(taken()).toEqual([]);
    refresh.returned();
    expect(refresh.settled(V2, true)).toBe(true);
    expect(taken()).toEqual(["renew", "extras", "intraday", "chart"]);
    expect(settle.mock.calls).toEqual([[V1, false], [V2, true]]);
    refresh.settled(V2, false);
    expect(taken()).toEqual([]);
    expect(settle).toHaveBeenLastCalledWith(V2, false);
  });

  it("只恢復沒換版：日K 只補沒載入成功的", () => {
    const { load, refresh, taken } = setup();
    refresh.settled(V1, false);
    refresh.settled(V1, true);
    expect(taken()).toEqual(["renew", "extras", "intraday"]);
    load.value = { kind: "error", message: "連不上伺服器" };
    refresh.settled(V1, true);
    expect(taken()).toEqual(["renew", "extras", "intraday", "chart"]);
  });

  it("換版時還在載入的標的也要重讀：那次請求可能早於換版", () => {
    const { load, refresh, taken } = setup();
    refresh.settled(V1, false);
    load.value = { kind: "loading" };
    refresh.settled(V2, false);
    expect(taken()).toContain("chart");
  });

  it("回前景本身不重讀圖表，只交給清單判斷間隔", () => {
    const { refresh, settle, taken } = setup();
    refresh.settled(V1, false);
    refresh.returned();
    refresh.settled(V1, false);
    expect(settle).toHaveBeenLastCalledWith(V1, true);
    expect(taken()).toEqual([]);
  });

  it("不在看盤頁時先記著，切回來合成一次；沒有事就不讀", () => {
    const { active, refresh, settle, taken } = setup(false);
    refresh.settled(V1, false);
    refresh.settled(V2, false);
    refresh.settled(V2, true);
    expect(taken()).toEqual([]);
    expect(settle).not.toHaveBeenCalled();
    active.value = true;
    expect(taken()).toEqual(["renew", "extras", "intraday", "chart"]);
    expect(settle.mock.calls).toEqual([[V2, true]]);
    active.value = false;
    active.value = true;
    expect(taken()).toEqual([]);
  });
});
