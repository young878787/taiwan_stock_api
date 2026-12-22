/** 重播中的線條與正式線條互不影響（計畫書 §1.6「線條隔離」）。 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { bindDrawingStore, createDrawingStore } from "../../../../src/chart/model/drawing/store";
import { createScratch } from "../../../../src/chart/model/replay/scratch";
import type { ChartPort } from "../../../../src/chart/port";
import type { DrawingSet } from "../../../../src/data";
import { FakeServer, fakeOutbox, ids, item, set } from "../chart_support_sync";

const S = "2330";
const names = (items: readonly { id: string }[]) => items.map((i) => i.id);

describe("重播中的暫時線條", () => {
  it("新增、修改、刪除都能復原與重做；做新動作後不能重做", () => {
    const scratch = createScratch();
    scratch.record([item("a")]);
    scratch.record([item("a"), item("b")]);
    scratch.record([item("b")]);
    expect(scratch.history()).toEqual({ undo: 3, redo: 0 });
    expect(scratch.undo()).toBe(true);
    expect(names(scratch.items())).toEqual(["a", "b"]);
    expect(scratch.redo()).toBe(true);
    expect(names(scratch.items())).toEqual(["b"]);
    scratch.undo();
    scratch.record([...scratch.items(), item("c")]);
    expect(scratch.redo()).toBe(false);
    while (scratch.undo());
    expect(scratch.items()).toEqual([]);
  });

  it("正式線條只當唯讀副本：改它、刪它都不算新增，也不進復原堆疊", () => {
    const scratch = createScratch();
    const saved = [item("old")];
    scratch.showSaved(saved);
    expect(scratch.items()).toMatchObject([{ id: "old", locked: true }]);
    expect(saved[0]?.locked).toBeUndefined();
    scratch.record([{ ...item("old"), locked: false }]);
    scratch.record([]);
    expect(scratch.history().undo).toBe(0);
    scratch.record([...scratch.items(), item("new")]);
    scratch.showSaved([]);
    expect(names(scratch.items())).toEqual(["new"]);
    // 關掉顯示之後，圖表若還回報舊線也不得混進新增的
    scratch.record([item("old"), ...scratch.items()]);
    expect(names(scratch.added())).toEqual(["new"]);
  });
});

describe("圖表與存檔脫鉤", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("脫鉤期間畫的線不送出、不進正式復原堆疊；別處的改動不混入，接回後才看到", async () => {
    const server = new FakeServer({ [S]: [item("old")] });
    const outbox = fakeOutbox();
    const store = createDrawingStore({ api: server.api, outbox });
    const shown: DrawingSet[] = [];
    let draw: (drawings: DrawingSet) => void = () => {};
    const port = {
      onDrawingsChange: (listener: (d: DrawingSet) => void) => ((draw = listener), () => {}),
      setDrawings: (d: DrawingSet) => void shown.push(d),
    } as unknown as ChartPort;
    const binding = bindDrawingStore(port, store);
    await binding.open(S);
    const before = shown.length;

    binding.hold();
    draw(set(S, item("temp")));
    server.write(S, "elsewhere", item("elsewhere"));
    store.receive({ symbol: S, rev: 2, client_id: "another" });
    await vi.advanceTimersByTimeAsync(1000);
    expect(server.batches).toEqual([]);
    expect(outbox.saved.get(S) ?? []).toEqual([]);
    expect(store.history(S)).toEqual({ undo: 0, redo: 0 });
    expect(shown).toHaveLength(before);

    binding.release();
    expect(ids(shown.at(-1))).toEqual(["old", "elsewhere"]);
    draw(set(S, item("old"), item("elsewhere"), item("mine")));
    await vi.advanceTimersByTimeAsync(1000);
    expect(server.items(S).map((i) => i.id)).toContain("mine");
  });
});
