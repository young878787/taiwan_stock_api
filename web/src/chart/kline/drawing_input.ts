/**
 * 圖表上的指標操作：命中、選取、拖動、放錨點、右鍵與雙擊。
 * 在外層以捕獲階段先看事件：屬於線條的手勢擋下 mousedown／touchstart，函式庫就不會跟著平移；
 * 其餘照舊放行（平移、縮放、十字線仍由函式庫處理）。
 */
import type { Pixel } from "../model/drawing/geometry";
import type { Draft, Modifiers } from "./drawing_draft";

export interface Hit {
  id: string;
  /** 命中的把手；null＝線身。 */
  handle: string | null;
  cursor: string;
  draggable: boolean;
}

export interface InputHooks {
  /** 主圖的繪圖區（不含價格軸）。 */
  main(): HTMLElement | null;
  /** 整張圖表（含副圖與座標軸）。 */
  root(): HTMLElement | null;
  draft(): Draft | null;
  hit(at: Pixel): Hit | null;
  hover(id: string | null): void;
  select(id: string | null): void;
  /** 由 from 開始拖動；之後每次移動給目前位置。 */
  dragStart(hit: Hit, from: Pixel): void;
  dragMove(at: Pixel, mods: Modifiers): void;
  dragEnd(commit: boolean): void;
  /** 繪圖內容有變，要重畫。 */
  drafted(): void;
  complete(): void;
  cancel(): void;
  activate(id: string): void;
  /** at 為主圖座標；不在主圖上時為 null。 */
  menu(client: Pixel, at: Pixel | null, hit: Hit | null): void;
}

/** 超過這個距離才算拖動，免得點一下就移位。 */
const DRAG_START = 4;
/** 剛畫完的這段時間內，雙擊的第二下不算「開啟設定」。 */
const SETTLE_MS = 400;

interface Press {
  id: number;
  from: Pixel;
  moved: boolean;
  kind: "draw" | "drag" | "empty";
  /** 這次按下放了第一個錨點：拖著放開就是第二點。 */
  first: boolean;
}

const modifiers = (event: MouseEvent): Modifiers => ({ shift: event.shiftKey, invert: event.ctrlKey || event.metaKey });
const far = (a: Pixel, b: Pixel): boolean => Math.hypot(a.x - b.x, a.y - b.y) >= DRAG_START;

export function attachInput(container: HTMLElement, hooks: InputHooks): () => void {
  let press: Press | null = null;
  let owned = false;
  let finishedAt = -Infinity;

  const locate = (event: MouseEvent): Pixel | null => {
    const main = hooks.main();
    if (!main || !main.contains(event.target as Node)) return null;
    return position(main, event);
  };
  const position = (main: HTMLElement, event: MouseEvent): Pixel => {
    const rect = main.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  };
  const setCursor = (cursor: string): void => {
    const main = hooks.main();
    if (main && main.style.cursor !== cursor) main.style.cursor = cursor;
  };
  const complete = (): void => {
    finishedAt = performance.now();
    hooks.complete();
  };

  const onDown = (event: PointerEvent): void => {
    owned = false;
    const at = event.isPrimary && event.button === 0 ? locate(event) : null;
    if (!at) return;
    const draft = hooks.draft();
    const hit = draft ? null : hooks.hit(at);
    press = { id: event.pointerId, from: at, moved: false, kind: draft ? "draw" : hit?.draggable ? "drag" : "empty", first: false };
    if (hit) hooks.select(hit.id);
    if (draft) {
      if (draft.freehand) draft.stroke([at]);
      else if (draft.placed() === 0) {
        // 多點工具按下就放第一點；一點就成立的等放開，按著還能調整位置
        if (draft.needed !== 1) press.first = draft.place(at, modifiers(event)) || draft.placed() > 0;
        else draft.preview(at, modifiers(event));
      } else draft.preview(at, modifiers(event));
      hooks.drafted();
    } else if (hit?.draggable) hooks.dragStart(hit, at);
    // 鎖定的線不攔截：照常平移圖表
    if (press.kind === "empty") return;
    owned = true;
    (hooks.main() as HTMLElement).setPointerCapture(event.pointerId);
  };

  const onMove = (event: PointerEvent): void => {
    const main = hooks.main();
    if (!main) return;
    // 平移圖表時在外面放開，收不到 pointerup
    if (press?.kind === "empty" && event.buttons === 0) press = null;
    if (!press) {
      const at = locate(event);
      const draft = hooks.draft();
      if (draft) {
        setCursor("");
        if (at) {
          draft.preview(at, modifiers(event));
          hooks.drafted();
        }
        return;
      }
      const hit = at && hooks.hit(at);
      hooks.hover(hit ? hit.id : null);
      setCursor(hit ? hit.cursor : "");
      return;
    }
    if (event.pointerId !== press.id) return;
    const at = position(main, event);
    press.moved ||= far(press.from, at);
    if (press.kind === "drag" && press.moved) hooks.dragMove(at, modifiers(event));
    if (press.kind !== "draw") return;
    const draft = hooks.draft();
    if (draft?.freehand) {
      const events = event.getCoalescedEvents();
      draft.stroke((events.length > 0 ? events : [event]).map((e) => position(main, e)));
    } else draft?.preview(at, modifiers(event));
    hooks.drafted();
  };

  const onUp = (event: PointerEvent): void => {
    if (!press || event.pointerId !== press.id) return;
    const { kind, moved, first } = press;
    press = null;
    const main = hooks.main();
    if (!main) return;
    const at = position(main, event);
    if (kind === "drag") return hooks.dragEnd(moved);
    if (kind === "empty") {
      if (!moved && !hooks.hit(at)) hooks.select(null);
      return;
    }
    const draft = hooks.draft();
    if (!draft) return;
    if (draft.freehand) {
      if (moved) return complete();
      draft.clearStroke();
    } else if ((!first || moved) && draft.place(at, modifiers(event))) return complete();
    hooks.drafted();
  };

  const onCancel = (event: PointerEvent): void => {
    if (!press || event.pointerId !== press.id) return;
    if (press.kind === "drag") hooks.dragEnd(false);
    if (press.kind === "draw") hooks.draft()?.clearStroke();
    press = null;
    hooks.drafted();
  };

  const guard = (event: Event): void => {
    if (owned) event.stopPropagation();
  };

  const onDouble = (event: MouseEvent): void => {
    const at = locate(event);
    if (!at) return;
    const draft = hooks.draft();
    const settling = performance.now() - finishedAt < SETTLE_MS;
    const hit = draft || settling ? null : hooks.hit(at);
    // 標示這次雙擊已有用途：導覽層就不當成雙擊空白處
    if (draft || settling || hit) event.preventDefault();
    if (draft?.needed === null && draft.placed() >= 2) complete();
    if (hit) hooks.activate(hit.id);
  };

  const onMenu = (event: MouseEvent): void => {
    if (!hooks.root()?.contains(event.target as Node)) return;
    event.preventDefault();
    event.stopPropagation();
    const draft = hooks.draft();
    if (draft) {
      if (draft.needed === null && !draft.freehand && draft.placed() >= 2) complete();
      else hooks.cancel();
      return;
    }
    const at = locate(event);
    const hit = at && hooks.hit(at);
    if (hit) hooks.select(hit.id);
    hooks.menu({ x: event.clientX, y: event.clientY }, at, hit);
  };

  const onKey = (event: KeyboardEvent): void => {
    const draft = hooks.draft();
    if (event.key !== "Enter" || !draft || draft.needed !== null || draft.freehand || draft.placed() < 2) return;
    if ((event.target as HTMLElement).closest?.("input, textarea, [contenteditable]")) return;
    // 焦點可能還在工具按鈕上：不擋的話 Enter 會再按一次按鈕
    event.preventDefault();
    event.stopPropagation();
    complete();
  };

  const onLeave = (): void => {
    if (!press) hooks.hover(null);
  };

  const lifetime = new AbortController();
  const capture = { capture: true, signal: lifetime.signal };
  container.addEventListener("pointerdown", onDown, capture);
  container.addEventListener("pointermove", onMove, capture);
  container.addEventListener("pointerup", onUp, capture);
  container.addEventListener("pointercancel", onCancel, capture);
  container.addEventListener("mousedown", guard, capture);
  container.addEventListener("touchstart", guard, { ...capture, passive: true });
  container.addEventListener("dblclick", onDouble, capture);
  container.addEventListener("contextmenu", onMenu, capture);
  container.addEventListener("pointerleave", onLeave, { signal: lifetime.signal });
  window.addEventListener("keydown", onKey, capture);
  return () => lifetime.abort();
}
