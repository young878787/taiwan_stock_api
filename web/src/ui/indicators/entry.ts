/** 開啟指標畫面的入口（第二期 W2 改成對話框）。showTab 切到側欄「指標」。 */
import type { Services } from "../services";

export const openIndicators: (services: Services, showTab: () => void) => void = (...[, showTab]) => showTab();

/** index＝版面指標清單中的位置。 */
export const openIndicatorSettings: (services: Services, index: number, showTab: () => void) => void = (...[, , showTab]) => showTab();
