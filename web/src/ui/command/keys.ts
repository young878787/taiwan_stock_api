/** 開啟指令面板與指標、截圖的快捷鍵。直接打字也會開面板。 */
import type { Services } from "../services";
import { isTyping, type KeyInput } from "../state/keyboard";
import type { PaletteMode } from "./parse";

/** 焦點在這些元素裡時，字母與符號留給它們。一般按鈕不算：點過按鈕後仍要能直接打代碼。 */
const BUSY = "dialog, [role=dialog], [role=alertdialog], [role=menu], .popover-content";

export const openPalette = (services: Pick<Services, "dialog">, mode: PaletteMode = "all"): void => {
  services.dialog.value = { kind: "palette", mode };
};

/** handled＝已處理並取消預設行為；type＝已聚焦輸入框，讓這個字元照常落進去；null＝不歸這裡管。 */
export function commandKey(event: KeyInput, services: Pick<Services, "dialog" | "exporter">, openIndicators: () => void): "handled" | "type" | null {
  const target = event.target as (KeyInput["target"] & { closest?: (selector: string) => unknown }) | null;
  if (event.isComposing || isTyping(target)) return null;
  if (event.ctrlKey || event.metaKey) {
    if (event.altKey || event.shiftKey || event.key.toLowerCase() !== "k") return null;
    openPalette(services);
    return "handled";
  }
  if (event.altKey) {
    if (event.code !== "KeyS" || event.shiftKey) return null;
    void services.exporter.saveImage();
    return "handled";
  }
  if (event.shiftKey || target?.closest?.(BUSY)) return null;
  if (event.key === "/") openIndicators();
  else if (event.key === ",") openPalette(services, "interval");
  // Process：輸入法接手的第一個鍵，也要先把焦點移進輸入框
  else if (/^[0-9A-Za-z]$/.test(event.key) || event.key === "Process") {
    openPalette(services);
    return "type";
  } else return null;
  return "handled";
}
