/** 籌碼與比較的抓取：競態、快取、失敗重試、座標切換與還原（計畫書 §1.4、V6）。 */
import { signal } from "@preact/signals";
import { describe, expect, it, vi } from "vitest";

import type { ChartPort, ChipsKind } from "../../../src/chart";
import { ApiError, type BarColumns, type BarsLoader, type Layout, type LoadEvent } from "../../../src/data";
import { addCompare, COMPARE_COLORS } from "../../../src/ui/extras/edits";
import { createExtrasFeed } from "../../../src/ui/extras/feed";
import { SWATCHES } from "../../../src/ui/drawing/colors";

const doc = (patch: Partial<Layout> = {}): Layout => ({ id: "default", name: "預設", ...patch }) as Layout;
const chipsDoc = (...kinds: ChipsKind[]) => doc({ chips: kinds.map((kind) => ({ kind, series: kind === "margin" ? "margin_balance" : "total" })) });
const flush = () => new Promise((resolve) => setTimeout(resolve));

function setup(initial: Layout, symbol: string | null = "2330") {
  const layout = signal<Layout>(initial);
  const shown = signal<string | null>(symbol);
  const port = { setChips: vi.fn(), setCompare: vi.fn() };
  const requests: { code: string; kind: string; signal: AbortSignal; resolve: (value: number | null) => void; reject: (error: unknown) => void }[] = [];
  const loads: { code: string; emit: (type: LoadEvent["type"]) => void; finish: () => void; fail: () => void; cancelled: boolean }[] = [];
  const notices: string[] = [];
  /** 哪一份籌碼是哪一檔的。 */
  const owner = new Map<unknown, string>();
  const feed = createExtrasFeed({
    api: {
      getChips: ((code: string, kind: string, _range: unknown, abort: AbortSignal) =>
        new Promise((resolve, reject) => {
          const columns = (value: number | null) => {
            const data = { date: ["2026-12-18"], margin_balance: [value] };
            owner.set(data, code);
            return { columns: data };
          };
          requests.push({ code, kind, signal: abort, resolve: (value) => resolve(columns(value)), reject });
          abort.addEventListener("abort", () => reject(new DOMException("", "AbortError")));
        })) as never,
    },
    createLoader: () => {
      let abort = () => {};
      return {
        load: (code, onEvent) =>
          new Promise((resolve, reject) => {
            const mine = {
              code,
              cancelled: false,
              emit: (type: LoadEvent["type"]) => onEvent({ type, bars: { n: 1 } as BarColumns, meta: { symbol: code } } as LoadEvent),
              finish: () => (mine.emit("complete"), resolve("complete" as never)),
              fail: () => reject(new Error("失敗")),
            };
            abort = () => ((mine.cancelled = true), resolve("aborted" as never));
            loads.push(mine);
          }),
        cancel: () => abort(),
      } as BarsLoader;
    },
    layout: () => layout.value,
    updateLayout: (edit) => (layout.value = edit(layout.peek())),
    port: signal(port as unknown as ChartPort),
    symbol: shown,
    notify: (message) => notices.push(message),
  });
  const chipsShown = () => (port.setChips.mock.lastCall?.[0] ?? []).map((p: { data: unknown }) => owner.get(p.data) ?? null);
  const compareShown = () => (port.setCompare.mock.lastCall?.[0] ?? []).map((c: { symbol: string }) => c.symbol);
  return { feed, layout, shown, port, requests, loads, notices, chipsShown, compareShown };
}

describe("籌碼", () => {
  it("換標的時取消未完成的請求；晚到的結果不會蓋到新標的", async () => {
    const t = setup(chipsDoc("margin"));
    expect(t.requests.map((r) => r.code)).toEqual(["2330"]);
    t.shown.value = "2317";
    expect(t.requests[0]?.signal.aborted).toBe(true);
    t.requests[1]?.resolve(1);
    await flush();
    expect(t.chipsShown()).toEqual(["2317"]);
    t.requests[0]?.resolve(9);
    await flush();
    expect(t.chipsShown()).toEqual(["2317"]);
    expect(t.feed.chips.value).toEqual({ margin: "ready" });
  });

  it("換標的當下先清掉上一檔的資料", async () => {
    const t = setup(chipsDoc("margin"));
    t.requests[0]?.resolve(1);
    await flush();
    t.shown.value = "2317";
    expect(t.chipsShown()).toEqual([null]);
    expect(t.feed.chips.value).toEqual({ margin: "loading" });
  });

  it("每檔每種只抓一次；快取最近 10 檔，用過的往後排", async () => {
    const t = setup(chipsDoc("margin"), null);
    const visit = async (code: string) => {
      const before = t.requests.length;
      t.shown.value = code;
      t.requests.slice(before).forEach((r) => r.resolve(1));
      await flush();
      return t.requests.length - before;
    };
    for (let i = 0; i < 10; i++) expect(await visit(`100${i}`)).toBe(1);
    expect(await visit("1000")).toBe(0);
    expect(await visit("2000")).toBe(1);
    expect(await visit("1000")).toBe(0);
    expect(await visit("1001")).toBe(1);
  });

  it("失敗可重試；404 與整段空白是沒有資料，不是失敗", async () => {
    const t = setup(chipsDoc("margin", "institutional"));
    t.requests[0]?.reject(new ApiError(500, "boom", null));
    t.requests[1]?.reject(new ApiError(404, "none", null));
    await flush();
    expect(t.feed.chips.value).toEqual({ margin: "error", institutional: "empty" });
    t.feed.retryChips("margin");
    expect(t.feed.chips.value.margin).toBe("loading");
    t.requests[2]?.resolve(null);
    await flush();
    expect(t.feed.chips.value.margin).toBe("empty");
  });

  it("改序列不重抓；關掉副圖就取消", () => {
    const t = setup(chipsDoc("margin"));
    t.feed.patchChips("margin", { series: "short_ratio" });
    expect(t.requests).toHaveLength(1);
    expect(t.port.setChips.mock.lastCall?.[0]).toMatchObject([{ kind: "margin", series: "short_ratio", data: null }]);
    t.feed.toggleChips("margin");
    expect(t.requests[0]?.signal.aborted).toBe(true);
    expect(t.layout.value.chips).toEqual([]);
    t.feed.toggleChips("institutional");
    expect(t.layout.value.chips).toEqual([{ kind: "institutional", series: "total" }]);
  });

  it("重新整理：完成前與失敗時都留著原本的資料", async () => {
    const t = setup(chipsDoc("margin"));
    t.requests[0]?.resolve(1);
    await flush();
    t.feed.refresh();
    expect(t.chipsShown()).toEqual(["2330"]);
    t.requests[1]?.reject(new Error("斷線"));
    await flush();
    expect(t.chipsShown()).toEqual(["2330"]);
    expect(t.feed.chips.value.margin).toBe("ready");
  });
});

describe("比較", () => {
  it("加第一檔改成百分比座標，移除最後一檔還原成加入前的座標", () => {
    const t = setup(doc({ price_scale: "log" }));
    t.feed.addCompare("2317");
    t.feed.addCompare("2303");
    expect(t.layout.value).toMatchObject({ price_scale: "percent", compare: [{ symbol: "2317" }, { symbol: "2303" }] });
    t.feed.removeCompare("2317");
    expect(t.layout.value.price_scale).toBe("percent");
    t.feed.removeCompare("2303");
    expect(t.layout.value).toMatchObject({ price_scale: "log", compare: [] });
  });

  it("重新整理頁面後不記得加入前的座標：還原成線性", () => {
    const t = setup(doc({ price_scale: "percent", compare: [{ symbol: "2317", color: "#4c6ef5" }] }));
    t.feed.removeCompare("2317");
    expect(t.layout.value.price_scale).toBe("linear");
  });

  it("最多 3 檔、不能加自己、不重複；顏色各不相同且移除後補位", () => {
    const t = setup(doc());
    for (const code of ["2330", "2317", "2317", "2303", "2454", "2412"]) t.feed.addCompare(code);
    const colors = () => (t.layout.value.compare ?? []).map(({ symbol, color }) => [symbol, color]);
    expect(colors()).toEqual([["2317", COMPARE_COLORS[0]], ["2303", COMPARE_COLORS[1]], ["2454", COMPARE_COLORS[2]]]);
    t.feed.removeCompare("2303");
    t.feed.addCompare("2412");
    expect(colors().at(-1)).toEqual(["2412", COMPARE_COLORS[1]]);
    expect(addCompare("9999")(t.layout.value)).toBe(t.layout.value);
  });

  it("預設色取自色盤，改色的選單才標得出目前是哪一色", () => {
    const palette = SWATCHES.map(([, color]) => color.toLowerCase());
    expect(COMPARE_COLORS.filter((color) => !palette.includes(color))).toEqual([]);
  });

  it("只有完整資料才畫；一檔失敗只影響那一檔，重試只重抓那一檔", async () => {
    const t = setup(doc());
    t.feed.addCompare("2317");
    t.feed.addCompare("2303");
    t.loads[0]?.emit("tail" as never);
    expect(t.compareShown()).toEqual([]);
    t.loads[0]?.finish();
    t.loads[1]?.fail();
    await flush();
    expect(t.compareShown()).toEqual(["2317"]);
    expect(t.feed.compare.value).toEqual({ "2317": "ready", "2303": "error" });
    t.feed.retryCompare("2303");
    expect(t.loads.map((l) => l.code)).toEqual(["2317", "2303", "2303"]);
    t.loads[2]?.finish();
    await flush();
    expect(t.compareShown()).toEqual(["2317", "2303"]);
  });

  it("換主標的保留清單；新主標的在清單中就移除並說明；移除的載入被取消", () => {
    const t = setup(doc());
    t.feed.addCompare("2317");
    t.feed.addCompare("2303");
    t.shown.value = "2454";
    expect(t.layout.value.compare).toHaveLength(2);
    expect(t.notices).toEqual([]);
    t.shown.value = "2317";
    expect(t.layout.value.compare?.map((c) => c.symbol)).toEqual(["2303"]);
    expect(t.loads[0]?.cancelled).toBe(true);
    expect(t.notices).toEqual(["2317 已是主標的，從比較清單移除"]);
  });

  it("比較期間被別處改成其他座標：改回百分比", () => {
    const t = setup(doc());
    t.feed.addCompare("2317");
    t.layout.value = { ...t.layout.value, price_scale: "log" };
    expect(t.layout.value.price_scale).toBe("percent");
  });
});
