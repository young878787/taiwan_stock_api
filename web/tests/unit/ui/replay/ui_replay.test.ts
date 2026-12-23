/** 重播的播放、快捷鍵、隨機起點與離開流程。 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ChartPort, DrawingBinding, DrawingStore, ReplayState } from "../../../../src/chart";
import { createScratch } from "../../../../src/chart/model/replay/scratch";
import type { DrawingItem, DrawingSet } from "../../../../src/data";
import { createReplayControl } from "../../../../src/ui/replay/control";
import { replayKey } from "../../../../src/ui/replay/keys";
import { createPlayer, randomDate } from "../../../../src/ui/replay/player";
import type { KeyInput } from "../../../../src/ui/state/keyboard";
import { columnsOf } from "../../chart/chart_support";
import { item } from "../../chart/chart_support_sync";

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("document", Object.assign(new EventTarget(), { visibilityState: "visible" }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("播放", () => {
  it("依速度前進，途中可換速度；走到底自動停", () => {
    let left = 8;
    const player = createPlayer(() => --left > 0);
    player.play();
    vi.advanceTimersByTime(2000);
    expect(left).toBe(6);
    player.setSpeed(10);
    vi.advanceTimersByTime(300);
    expect(left).toBe(3);
    player.setSpeed(0.5);
    vi.advanceTimersByTime(1900);
    expect(left).toBe(3);
    player.setSpeed(3);
    vi.advanceTimersByTime(5000);
    expect(left).toBe(0);
    expect(player.playing.value).toBe(false);
  });

  it("沒在播放時換速度不會自己開始", () => {
    const step = vi.fn(() => true);
    const player = createPlayer(step);
    player.setSpeed(10);
    vi.advanceTimersByTime(1000);
    expect(step).not.toHaveBeenCalled();
  });
});

it("隨機起點：前後都留一段；資料太少也有結果", () => {
  const dates = Array.from({ length: 1000 }, (_, i) => i);
  expect(randomDate(dates, () => 0)).toBe(120);
  expect(randomDate(dates, () => 0.999999)).toBe(879);
  expect(randomDate([5], () => 0.5)).toBe(5);
  expect(randomDate([])).toBeNull();
});

describe("快捷鍵", () => {
  const press = (key: string, more: Partial<KeyInput> = {}): KeyInput => ({
    key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, isComposing: false, target: null, ...more,
  });
  it("空白鍵或 Shift+↓ 播放，←／→ 有沒有 Shift 都能進退", () => {
    expect(replayKey(press(" "))).toBe("toggle");
    expect(replayKey(press("ArrowDown", { shiftKey: true }))).toBe("toggle");
    expect(replayKey(press("ArrowDown"))).toBeNull();
    for (const shiftKey of [true, false]) {
      expect(replayKey(press("ArrowRight", { shiftKey }))).toBe("forward");
      expect(replayKey(press("ArrowLeft", { shiftKey }))).toBe("back");
    }
  });
  it("輸入框、輸入法組字、系統組合鍵與鍵盤焦點在按鈕上時不搶", () => {
    expect(replayKey(press(" ", { target: { tagName: "INPUT" } }))).toBeNull();
    expect(replayKey(press("ArrowLeft", { target: { tagName: "SELECT" } }))).toBeNull();
    expect(replayKey(press(" ", { isComposing: true }))).toBeNull();
    expect(replayKey(press("ArrowLeft", { altKey: true }))).toBeNull();
    expect(replayKey(press(" "), true)).toBeNull();
  });
});

/** 只有重播會用到的圖表行為：10 根 K 棒，走到底為止。 */
function setup(saved: DrawingItem[] = [item("old")]) {
  const dates = Array.from({ length: 10 }, (_, i) => `2026-03-${String(i + 2).padStart(2, "0")}`);
  const prices = dates.map(() => 100);
  const symbol = "2330";
  const bars = columnsOf({ date: dates, open: prices, high: prices, low: prices, close: prices });
  let at: number | null = null;
  let items: DrawingItem[] = [...saved];
  const onReplay = new Set<(s: ReplayState | null) => void>();
  const onDraw = new Set<(d: DrawingSet) => void>();
  const onTool = new Set<(t: string | null) => void>();
  let pick: ((date: string) => void) | null = null;
  const state = () => (at === null ? null : { date: dates[at] as string, atEnd: at === 9 });
  const move = (next: number | null) => {
    at = next;
    onReplay.forEach((l) => l(state()));
  };
  const on = <T>(set: Set<T>) => (l: T) => (set.add(l), () => set.delete(l));
  const port = {
    setReplay: (d: string | null) => move(d === null ? null : Math.max(0, dates.filter((x) => x <= d).length - 1)),
    getReplay: state,
    stepReplay: (n: number) => (at === null || at + n < 0 || at + n > 9 ? false : (move(at + n), true)),
    pickBar: (l: (d: string) => void) => ((pick = l), () => (pick = null)),
    setDrawings: (d: DrawingSet) => void (items = [...d.items]),
    cancelDrawing: () => {},
    selectDrawing: () => {},
    onReplayChange: on(onReplay),
    onDrawingsChange: on(onDraw),
    onToolChange: on(onTool),
  } as unknown as ChartPort;
  const server = { saved: [...saved], held: false, saves: 0 };
  const store = {
    current: () => ({ items: server.saved }),
    save: (d: DrawingSet) => void ((server.saved = [...d.items]), server.saves++),
  } as unknown as DrawingStore;
  const binding = {
    hold: () => void (server.held = true),
    release: () => void ((server.held = false), (items = [...server.saved])),
  } as unknown as DrawingBinding;
  const notify = vi.fn();
  const replay = createReplayControl({ source: () => ({ symbol, bars }), onChange: () => {}, notify });
  const detach = replay.attach({ port, store, binding, createScratch });
  return {
    replay, server, dates, notify, detach,
    items: () => items.map((i) => i.id),
    draw: (id: string) => {
      items = [...items, item(id)];
      onDraw.forEach((l) => l({ schema_version: 2, symbol, interval: "1d", items }));
    },
    clickBar: (date: string) => pick?.(date),
    picking: () => pick !== null,
    useTool: () => onTool.forEach((l) => l("trend_line")),
  };
}

describe("重播流程", () => {
  it("點起點 → 播放到底自動停 → 離開，正式線條復原", () => {
    const t = setup();
    t.replay.pick();
    expect(t.replay.picking.value).toBe(true);
    t.clickBar(t.dates[6] as string);
    expect(t.picking()).toBe(false);
    expect(t.replay.date.value).toBe(t.dates[6]);
    expect(t.items()).toEqual([]);
    t.replay.togglePlay();
    vi.advanceTimersByTime(3000);
    expect(t.replay.state.value).toEqual({ date: t.dates[9], atEnd: true });
    expect(t.replay.player.playing.value).toBe(false);
    t.replay.togglePlay();
    expect(t.replay.player.playing.value).toBe(false);
    t.replay.leave();
    expect(t.replay.date.value).toBeNull();
    expect(t.items()).toEqual(["old"]);
    expect(t.server).toMatchObject({ held: false, saves: 0 });
  });

  it("有新線條時先問：丟棄、保留或繼續；換標的等回答後才執行", () => {
    for (const [keep, expected] of [[false, ["old"]], [true, ["old", "new"]]] as const) {
      const t = setup();
      const then = vi.fn();
      t.replay.start(t.dates[3] as string);
      t.draw("new");
      t.replay.leave(then);
      expect(t.replay.leaving.value?.count).toBe(1);
      expect(then).not.toHaveBeenCalled();
      t.replay.resolveLeave(null);
      expect(t.replay.date.value).toBe(t.dates[3]);
      t.replay.leave(then);
      t.replay.resolveLeave(keep);
      expect(then).toHaveBeenCalledOnce();
      expect(t.replay.date.value).toBeNull();
      expect(t.server.saved.map((i) => i.id)).toEqual(expected);
      expect(t.items()).toEqual(expected);
    }
  });

  it("保留時超過線條上限：放得下的才留，並告知", () => {
    const t = setup(Array.from({ length: 499 }, (_, i) => item(`s${i}`)));
    t.replay.start(t.dates[3] as string);
    t.draw("a");
    t.draw("b");
    t.replay.leave();
    t.replay.resolveLeave(true);
    expect(t.server.saved).toHaveLength(500);
    expect(t.notify).toHaveBeenCalledWith(expect.stringContaining("1 條沒有保留"));
  });

  it("復原只作用在重播中的線；沒在重播時交給正式堆疊", () => {
    const t = setup();
    expect(t.replay.undo()).toBeNull();
    t.replay.start(t.dates[3] as string);
    t.replay.toggleSaved();
    t.draw("new");
    expect(t.items()).toEqual(["old", "new"]);
    expect(t.replay.undo()).toBe(true);
    expect(t.items()).toEqual(["old"]);
    expect(t.replay.undo()).toBe(false);
    expect(t.replay.redo()).toBe(true);
    t.replay.toggleSaved();
    expect(t.items()).toEqual(["new"]);
    expect(t.server.saves).toBe(0);
  });

  it("分頁隱藏、開始畫線、手動步進都會暫停", () => {
    const t = setup();
    t.replay.start(t.dates[0] as string);
    const { playing } = t.replay.player;
    for (const stop of [
      () => {
        Object.assign(document, { visibilityState: "hidden" });
        document.dispatchEvent(new Event("visibilitychange"));
      },
      t.useTool,
      () => t.replay.step(1),
    ]) {
      t.replay.togglePlay();
      expect(playing.value).toBe(true);
      stop();
      expect(playing.value).toBe(false);
    }
  });

  it("卸載圖表時停止播放並接回存檔", () => {
    const t = setup();
    t.replay.start(t.dates[0] as string);
    t.replay.togglePlay();
    t.detach();
    expect(t.replay.player.playing.value).toBe(false);
    expect(t.replay.date.value).toBeNull();
    expect(t.server.held).toBe(false);
  });
});
