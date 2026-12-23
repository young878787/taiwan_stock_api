/**
 * K 棒重播的流程：選起點 → 重播（步進、播放、跳日期）→ 離開。
 * 重播期間圖表與線條存檔脫鉤：畫的線是暫時的，離開時才問要不要留。
 */
import { computed, signal } from "@preact/signals";

import type { ChartPort, DrawingBinding, DrawingStore, ReplayState, Scratch } from "../../chart";
import { daysToIso, type BarColumns, type DrawingItem } from "../../data";
import { createPlayer, randomDate } from "./player";

/** 契約上限（drawing.schema.json）。 */
const MAX_ITEMS = 500;

export interface ReplayHost {
  port: ChartPort;
  store: DrawingStore;
  binding: DrawingBinding;
  createScratch: () => Scratch;
}

export interface ReplayDeps {
  /** 圖表上的標的與它的完整日K；還沒載入時為 null。 */
  source(): { symbol: string; bars: BarColumns } | null;
  /** 目前不能重播的原因；可以時為 null。省略＝一律可以。 */
  blocked?(): string | null;
  /** 重播日或線條改變：圖例以外的顯示要重取。 */
  onChange(): void;
  notify(message: string): void;
}

export function createReplayControl({ source, blocked, onChange, notify }: ReplayDeps) {
  const picking = signal(false);
  const state = signal<ReplayState | null>(null);
  const showSaved = signal(false);
  /** 離開前要先決定去留的新線條數。 */
  const leaving = signal<{ count: number; then: () => void } | null>(null);
  let host: ReplayHost | null = null;
  let scratch: Scratch | null = null;
  let stopPicking: (() => void) | null = null;

  const step = (count: number): boolean => host?.port.stepReplay(count) ?? false;
  // 最後一根走完就停，不等下一拍
  const player = createPlayer(() => step(1) && !host?.port.getReplay()?.atEnd);

  const cancelPick = (): boolean => {
    if (!picking.peek()) return false;
    stopPicking?.();
    stopPicking = null;
    picking.value = false;
    return true;
  };

  /** 圖上改成「正式線條的副本＋重播中新增的」。 */
  const redraw = () => {
    const symbol = source()?.symbol;
    if (!host || !scratch || !symbol) return;
    host.port.setDrawings({ schema_version: 2, symbol, interval: "1d", items: scratch.items() });
    onChange();
  };
  const savedItems = (): readonly DrawingItem[] => host?.store.current(source()?.symbol ?? "")?.items ?? [];

  const refused = (): boolean => {
    const reason = blocked?.() ?? null;
    if (reason !== null) notify(reason);
    return reason !== null;
  };

  const start = (date: string): void => {
    const from = source();
    if (!host || !from || refused()) return;
    cancelPick();
    player.pause();
    if (!scratch) {
      host.port.cancelDrawing();
      host.port.selectDrawing(null);
      host.binding.hold();
      scratch = host.createScratch();
      showSaved.value = false;
      redraw();
    }
    host.port.setReplay(date);
    if (host.port.getReplay() === null) {
      finish(false);
      notify("這檔沒有可以重播的 K 棒");
    }
  };

  const finish = (keep: boolean): void => {
    const added = scratch?.added() ?? [];
    player.pause();
    leaving.value = null;
    if (!host || !scratch) return;
    scratch = null;
    host.port.cancelDrawing();
    host.port.setReplay(null);
    const saved = savedItems();
    const symbol = source()?.symbol;
    if (keep && symbol) {
      const kept = added.slice(0, Math.max(0, MAX_ITEMS - saved.length));
      if (kept.length < added.length) notify(`線條數已達上限 ${MAX_ITEMS}，有 ${added.length - kept.length} 條沒有保留`);
      host.store.save({ schema_version: 2, symbol, interval: "1d", items: [...saved, ...kept] });
    }
    host.binding.release();
    onChange();
  };

  /** 離開重播後接著做 then；有新線條時先問去留。沒在重播就直接做。 */
  const leave = (then: () => void = () => {}): void => {
    cancelPick();
    player.pause();
    const count = scratch?.added().length ?? 0;
    if (count > 0) leaving.value = { count, then };
    else {
      finish(false);
      then();
    }
  };

  const move = (action: (tools: ReplayHost) => void) => {
    player.pause();
    if (host && scratch) action(host);
  };
  const history = (change: "undo" | "redo") => {
    const done = scratch?.[change]() ?? false;
    if (done) redraw();
    return done;
  };

  return {
    picking,
    state,
    /** 重播日 T（YYYY-MM-DD）；沒有在重播時為 null。T 之後的資料一律不得顯示。 */
    date: computed(() => state.value?.date ?? null),
    showSaved,
    leaving,
    player,
    /** 完整序列的交易日（1970-01-01 起的日數）；還沒載入時為 null。 */
    dates: () => {
      const dates = source()?.bars.date;
      return dates && dates.length > 0 ? dates : null;
    },

    pick(): void {
      if (!host || !source() || refused()) return;
      player.pause();
      cancelPick();
      host.port.cancelDrawing();
      picking.value = true;
      stopPicking = host.port.pickBar(start);
    },
    cancelPick,
    start,
    startRandom(): void {
      const day = randomDate(source()?.bars.date ?? []);
      if (day !== null) start(daysToIso(day));
    },
    step: (count: number) => move(() => step(count)),
    toEnd: () => move(({ port }) => port.setReplay("9999-12-31")),
    togglePlay(): void {
      if (scratch && !state.peek()?.atEnd) player.toggle();
    },
    toggleSaved(): void {
      if (!scratch) return;
      showSaved.value = !showSaved.peek();
      scratch.showSaved(showSaved.peek() ? savedItems() : []);
      redraw();
    },
    leave,
    /** 回答去留；null＝繼續重播。 */
    resolveLeave(keep: boolean | null): void {
      const pending = leaving.peek();
      leaving.value = null;
      if (keep === null || !pending) return;
      finish(keep);
      pending.then();
    },
    /** 不詢問直接離開（標的已經換掉）。 */
    abandon(): void {
      cancelPick();
      finish(false);
    },

    /** 重播中的復原／重做只作用在暫時的線；沒在重播時為 null，由正式堆疊處理。 */
    undo: () => (scratch ? history("undo") : null),
    redo: () => (scratch ? history("redo") : null),
    history: () => scratch?.history() ?? null,

    /** 接上圖表；回傳卸載函式。 */
    attach(next: ReplayHost): () => void {
      host = next;
      const onHidden = () => {
        if (document.visibilityState === "hidden") player.pause();
      };
      document.addEventListener("visibilitychange", onHidden);
      const off = [
        next.port.onReplayChange((replay) => {
          state.value = replay;
          onChange();
          // 不是從這裡結束的（換到週期是分K 的版面）：照樣問新畫的線要不要留
          if (replay === null && scratch) leave();
        }),
        next.port.onDrawingsChange(({ items }) => {
          scratch?.record(items);
          onChange();
        }),
        // 畫線時停下來，不讓圖一直往前跑
        next.port.onToolChange((tool) => {
          if (tool === null) return;
          player.pause();
          cancelPick();
        }),
        () => document.removeEventListener("visibilitychange", onHidden),
      ];
      return () => {
        cancelPick();
        finish(false);
        off.forEach((unsubscribe) => unsubscribe());
        host = null;
        state.value = null;
      };
    },
  };
}

export type ReplayControl = ReturnType<typeof createReplayControl>;
