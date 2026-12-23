/** 開啟指標畫面的入口：頂欄、側欄、圖例、右鍵選單共用。 */
import type { Services } from "../services";

export function openIndicators(services: Services): void {
  services.dialog.value = { kind: "indicators" };
}

/** index＝版面指標清單中的位置。 */
export function openIndicatorSettings(services: Services, index: number): void {
  services.dialog.value = { kind: "indicator-settings", index };
}
