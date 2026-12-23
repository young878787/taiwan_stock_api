/** 看盤頁的導覽快捷鍵。重播中的 ←／→ 由重播先接手（ui/replay/keys.ts），不會走到這裡。 */
import type { Layout } from "../../data";
import type { Services } from "../services";
import { isTyping, type KeyInput } from "../state/keyboard";

export type NavAction =
  | "older"
  | "newer"
  | "older-half"
  | "newer-half"
  | "zoom-in"
  | "zoom-out"
  | "latest"
  | "earliest"
  | "reset"
  | "goto"
  | "invert"
  | "log"
  | "percent";

const PLAIN: Record<string, NavAction> = { ArrowLeft: "older", ArrowRight: "newer", End: "latest", Home: "earliest" };
const COMMAND: Record<string, NavAction> = { ArrowLeft: "older-half", ArrowRight: "newer-half", ArrowUp: "zoom-in", ArrowDown: "zoom-out" };
/** Mac 的 ⌥ 會把 key 換成特殊字元，所以看實體按鍵。 */
const ALT: Record<string, NavAction> = { KeyR: "reset", KeyG: "goto", KeyI: "invert", KeyL: "log", KeyP: "percent" };

const ZOOM_STEP = 1.2;
/** 這些元件自己使用方向鍵、Home 與 End。 */
const OWNS_ARROWS = '[role="menu"], [role="listbox"], [role="tablist"], [role="separator"], .grip, header[tabindex]';

/** ownsArrows＝焦點在自己會用方向鍵的元件上。 */
export function navAction(event: KeyInput, ownsArrows = false): NavAction | null {
  if (event.isComposing || event.shiftKey || isTyping(event.target)) return null;
  const command = event.ctrlKey || event.metaKey;
  if (event.altKey) return command ? null : (ALT[event.code ?? ""] ?? null);
  return ownsArrows ? null : ((command ? COMMAND : PLAIN)[event.key] ?? null);
}

/** 再按一次回到線性。比較時座標固定為百分比，不切換。 */
export const nextScale = (layout: Layout, wanted: "log" | "percent"): Layout["price_scale"] =>
  layout.compare?.length ? (layout.price_scale ?? "linear") : layout.price_scale === wanted ? "linear" : wanted;

/** 有處理時回傳 true（呼叫端會取消瀏覽器預設行為，例如 ⌘+← 的上一頁）。 */
export function navKey(event: KeyInput, services: Services): boolean {
  const target = event.target as HTMLElement | null;
  const action = navAction(event, target?.closest?.(OWNS_ARROWS) != null);
  if (action === null) return false;
  const port = services.chart.port.peek();
  const layout = services.layouts.current.peek();
  // 圖還沒好也算處理過：⌘+← 不能變成離開頁面
  if (!port || !layout || services.chart.load.peek().kind !== "ready") return true;
  const half = (): number => {
    const view = port.getViewport();
    const bars = port.getBars();
    if (!view) return 1;
    const visible = bars.findIndex(({ date }) => date === view.to) - bars.findIndex(({ date }) => date === view.from) + 1;
    return Math.max(1, Math.round(visible / 2));
  };
  switch (action) {
    case "older":
      port.scrollBars(-1);
      break;
    case "newer":
      port.scrollBars(1);
      break;
    case "older-half":
      port.scrollBars(-half());
      break;
    case "newer-half":
      port.scrollBars(half());
      break;
    case "zoom-in":
      port.zoomBy(ZOOM_STEP);
      break;
    case "zoom-out":
      port.zoomBy(1 / ZOOM_STEP);
      break;
    case "latest":
      port.scrollToLatest(false);
      break;
    case "earliest":
      port.scrollToEarliest();
      break;
    case "reset":
      port.resetView();
      break;
    case "goto":
      services.dialog.value = { kind: "goto" };
      break;
    case "invert":
      services.patchLayout({ invert_scale: !(layout.invert_scale ?? false) });
      break;
    case "log":
    case "percent":
      services.patchLayout({ price_scale: nextScale(layout, action) });
  }
  return true;
}

/** Esc：還原最大化的副圖；有做事時回傳 true。 */
export function navEscape({ chart }: Services): boolean {
  const port = chart.port.peek();
  const key = port?.getViewState().maximized;
  if (!port || !key) return false;
  port.setPaneState(key, "normal");
  return true;
}
