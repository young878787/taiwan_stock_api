/** 在圖上點一根 K 棒：分得出「點一下」與「拖動平移」，滑鼠與觸控都適用。 */
const CLICK_SLOP = 6;
const DOUBLE_MS = 500;

/** onPick 的 x 相對於容器左緣；回傳取消函式。 */
export function listenPick(container: HTMLElement, onPick: (x: number) => void): () => void {
  let start: { id: number; x: number; y: number } | null = null;
  const onDown = (event: PointerEvent) => {
    start = event.isPrimary && event.button === 0 ? { id: event.pointerId, x: event.clientX, y: event.clientY } : null;
  };
  const onUp = (event: PointerEvent) => {
    const from = start;
    start = null;
    if (from?.id !== event.pointerId || Math.hypot(event.clientX - from.x, event.clientY - from.y) > CLICK_SLOP) return;
    // 快速點兩下時，第二下不算雙擊圖面（最大化）
    window.addEventListener("dblclick", (e) => e.preventDefault(), { capture: true, once: true, signal: AbortSignal.timeout(DOUBLE_MS) });
    onPick(event.clientX - container.getBoundingClientRect().left);
  };
  container.addEventListener("pointerdown", onDown, true);
  // 觸控拖動時瀏覽器會改發 pointercancel：不算點選
  window.addEventListener("pointerup", onUp, true);
  return () => {
    container.removeEventListener("pointerdown", onDown, true);
    window.removeEventListener("pointerup", onUp, true);
  };
}
